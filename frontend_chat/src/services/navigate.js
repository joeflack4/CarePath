// The page's address: /#<page>, then for the admin the patient, such as /#labs/MRN1001?show=everyone.
// The admin's Agents page has pages of its own instead, such as /#agents/try, so has the Data hub: /#hub/record/<id>, Guidelines:
// /#guidelines/documents, and Help: /#help/<article>/<heading>.
export const OUTSIDE = 'outside'; // A record from the public SMART sandbox, on the Charts page only

const PAGE_IDS = ['home', 'chat', 'labs', 'charts', 'inbox', 'agents', 'hub', 'guidelines', 'limits', 'help', 'helpdesk'];
const OWN_PAGES = ['agents', 'hub', 'guidelines', 'help']; // What follows their name is theirs
const OLD_PAGES = { patient: 'home', history: 'chat', feed: 'labs' };

/** Open a page of the app, such as "chat" or "home/MRN1001". */
export function goTo(address) {
  window.location.hash = address;
}

function decode(text) {
  try {
    return decodeURIComponent(text);
  } catch {
    return '';
  }
}

/** What an address asks for. Addresses from earlier versions of the app still work. */
export function readAddress(hash) {
  const [path, query] = hash.replace(/^#/, '').split('?');
  const [name, param = '', ...more] = path.split('/');
  if (OWN_PAGES.includes(name)) return { page: name, sub: [param, ...more].join('/'), mrn: null, outside: false, everyone: false, growth: null };
  const options = new URLSearchParams(query);
  const patient = decode(param);
  const growth = options.get('growth');
  let page = OLD_PAGES[name] || (PAGE_IDS.includes(name) ? name : 'home');
  // The growth chart's access page returns to "patient"
  if (name === 'patient' && (growth || patient === OUTSIDE)) page = 'charts';
  return {
    page,
    outside: page === 'charts' && patient === OUTSIDE,
    mrn: patient === OUTSIDE ? null : patient || null,
    everyone: page === 'labs' && (name === 'feed' || options.get('show') === 'everyone'),
    growth: page === 'charts' ? growth : null,
  };
}

/** The address of a page. A patient's never has a record number in it, because it could only be their own. */
export function writeAddress({ page, sub, mrn, outside, everyone, growth }, role) {
  if (OWN_PAGES.includes(page)) return sub ? `${page}/${sub}` : page;
  if (page === 'limits' || page === 'helpdesk') return page;
  const patient = outside ? OUTSIDE : role === 'admin' && mrn;
  const query = growth ? `?growth=${encodeURIComponent(growth)}` : everyone && role === 'admin' ? '?show=everyone' : '';
  return page + (patient ? `/${encodeURIComponent(patient)}` : '') + query;
}
