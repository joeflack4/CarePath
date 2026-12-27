// The APIs are at /api for the page, and at the root in the services
function handler(event) {
  var request = event.request;
  // How one of our services shows another who it is. Never from outside
  delete request.headers['x-service-token'];
  var uri = request.uri.replace(/^\/api(?=\/|$)/, '') || '/';
  // The agents' way back into the app is not for visitors. Looked at as the service will read it
  var path;
  try {
    path = decodeURIComponent(uri);
  } catch (error) {
    return { statusCode: 404, statusDescription: 'Not Found' };
  }
  if (/^\/+agent-(tools|model)(\/|$)/.test(path)) {
    return { statusCode: 404, statusDescription: 'Not Found' };
  }
  request.uri = uri;
  return request;
}
