// Paths that reach the database API as they are
function handler(event) {
  var request = event.request;
  // How one of our services shows another who it is. Never from outside
  delete request.headers['x-service-token'];
  return request;
}
