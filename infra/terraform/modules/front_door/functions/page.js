// A page's address that isn't a file gets the app. Here and not in custom_error_response, which is for the whole
// distribution and would turn the API's 403 and 404 into the page too
function handler(event) {
  var request = event.request;
  if (!/\.[^\/]*$/.test(request.uri)) {
    request.uri = '/index.html';
  }
  return request;
}
