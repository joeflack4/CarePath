"""Small things about the Temporal server that the API and the worker share."""
from datetime import timedelta

from google.protobuf.duration_pb2 import Duration
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, RegisterNamespaceRequest
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

RETENTION = timedelta(days=3)  # How long an ended case can still be read
RPC = timedelta(seconds=5)


async def connect(address: str, namespace: str) -> Client:
    return await Client.connect(address, namespace=namespace)


async def has_namespace(client: Client) -> None:
    """Raises if the server can't be reached or doesn't have the namespace."""
    await client.workflow_service.describe_namespace(DescribeNamespaceRequest(namespace=client.namespace), timeout=RPC)


async def ensure_namespace(client: Client) -> None:
    try:
        await has_namespace(client)
        return
    except RPCError as error:
        if error.status != RPCStatusCode.NOT_FOUND:
            raise
    retention = Duration()
    retention.FromTimedelta(RETENTION)
    try:
        await client.workflow_service.register_namespace(
            RegisterNamespaceRequest(namespace=client.namespace, workflow_execution_retention_period=retention), timeout=RPC)
    except RPCError as error:
        if error.status != RPCStatusCode.ALREADY_EXISTS:
            raise
