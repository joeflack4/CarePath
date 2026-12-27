// The agent service is at /agents-service for the app on Cloud Run, and at the root in the service
function handler(event) {
  var request = event.request;
  request.uri = request.uri.replace(/^\/agents-service(?=\/|$)/, '') || '/';
  return request;
}
