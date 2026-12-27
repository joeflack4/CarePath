# The Cloud Run service of the data hub, made from deploy/targets.json (scripts/cloudrun.sh, "hub"). One instance, four containers,
# which reach each other at localhost. Only "hub" takes requests. The images of other people are pinned by digest.
# Arguments: $t the target, $name the service, $identity its service account, $image and $airflow the two images.
.[$t].ingestion as $hub

| def plain: to_entries | map({name: .key, value});
  def secret($setting): {name: $setting, valueFrom: {secretKeyRef: ($hub.secrets[$setting] | split(":") | {name: .[0], key: .[1]})}};
  def limits($cpu; $memory): {limits: {cpu: $cpu, memory: $memory}};
  def probe($how): $how + {periodSeconds: 10, timeoutSeconds: 5, failureThreshold: 24};  # Four minutes, the most that Cloud Run waits

  # Both of CarePath's containers. MLLP is off: Cloud Run takes HTTP only. Kafka starts empty, so what was queued is queued again
  ({HUB_KAFKA: "localhost:9092", HUB_AIRFLOW_URL: "http://localhost:8080", HUB_MLLP_PORT: "0", HUB_KAFKA_KEEPS: "false"} + ($hub.env // {})) as $env

| {
    apiVersion: "serving.knative.dev/v1",
    kind: "Service",
    metadata: {name: $name, annotations: {"run.googleapis.com/ingress": "all", "run.googleapis.com/invoker-iam-disabled": "false"}},
    spec: {template: {
      metadata: {annotations: {
        "autoscaling.knative.dev/maxScale": "1",
        "run.googleapis.com/cpu-throttling": "false",  # Airflow works between requests
        "run.googleapis.com/startup-cpu-boost": "true",
        "run.googleapis.com/execution-environment": "gen2",
        "run.googleapis.com/container-dependencies": ({hub: ["kafka"], airflow: ["postgres", "kafka"]} | tojson)
      }},
      spec: {
        serviceAccountName: $identity, containerConcurrency: 20, timeoutSeconds: 120,
        # Money: 2 vCPU and 4 GiB in all. Ask Joe before raising them
        containers: [
          {name: "hub", image: $image, ports: [{containerPort: 8010}],
           env: (($env | plain) + [secret("HUB_DATABASE_URL"), secret("HUB_APP_KEY")]),
           resources: limits("250m"; "512Mi"),
           startupProbe: probe({httpGet: {path: "/api/health", port: 8010}})},
          {name: "kafka", image: "apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f",
           env: ({
             # Not only localhost, or Cloud Run's startup probe can't reach it. From outside, only the hub's port can be reached
             KAFKA_NODE_ID: "1", KAFKA_PROCESS_ROLES: "broker,controller",
             KAFKA_LISTENERS: "PLAINTEXT://:9092,CONTROLLER://localhost:9093", KAFKA_ADVERTISED_LISTENERS: "PLAINTEXT://localhost:9092",
             KAFKA_LISTENER_SECURITY_PROTOCOL_MAP: "PLAINTEXT:PLAINTEXT,CONTROLLER:PLAINTEXT", KAFKA_CONTROLLER_LISTENER_NAMES: "CONTROLLER",
             KAFKA_CONTROLLER_QUORUM_VOTERS: "1@localhost:9093", KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR: "1",
             KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR: "1", KAFKA_TRANSACTION_STATE_LOG_MIN_ISR: "1",
             KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS: "0", KAFKA_NUM_PARTITIONS: "3",
             KAFKA_LOG_DIRS: "/tmp/kafka-logs",  # In memory, as all of an instance's disk
             KAFKA_LOG_RETENTION_BYTES: "8388608", KAFKA_LOG_SEGMENT_BYTES: "4194304",  # For each of 9 partitions: it's memory
             KAFKA_LOG_RETENTION_CHECK_INTERVAL_MS: "15000", KAFKA_OFFSETS_TOPIC_NUM_PARTITIONS: "3",
             KAFKA_HEAP_OPTS: "-Xms256m -Xmx384m"
           } | plain),
           resources: limits("500m"; "768Mi"),
           startupProbe: probe({tcpSocket: {port: 9092}})},
          # All of Airflow's parts in one (service_hub/airflow/start.py). Its API is reachable only inside the instance, so it
          # has no sign-in, and its parts' key is made anew at each start
          {name: "airflow", image: $airflow, args: ["all"],
           env: ((($env + {
             HUB_AIRFLOW_DATABASE_URL: "postgresql://airflow@localhost:5432/airflow",
             AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS: "true"
           }) | plain) + [secret("HUB_DATABASE_URL")]),
           resources: limits("1000m"; "2560Mi"),
           startupProbe: probe({httpGet: {path: "/api/v2/monitor/health", port: 8080}})},
          {name: "postgres", image: "postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57",
           # Airflow's own tables, gone with the instance. Without a password: only this instance's containers can reach it
           env: ({POSTGRES_USER: "airflow", POSTGRES_DB: "airflow", POSTGRES_HOST_AUTH_METHOD: "trust"} | plain),
           resources: limits("250m"; "256Mi"),
           startupProbe: probe({tcpSocket: {port: 5432}})}
        ]
      }
    }}
  }
