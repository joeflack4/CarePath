/** Open a page of the app, such as "chat" or "patient/MRN1001". */
export function goTo(address) {
  window.location.hash = address;
}
