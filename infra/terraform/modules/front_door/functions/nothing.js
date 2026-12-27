// Without the app there's nothing at other paths, and no service is asked
function handler(event) {
  return { statusCode: 404, statusDescription: 'Not Found' };
}
