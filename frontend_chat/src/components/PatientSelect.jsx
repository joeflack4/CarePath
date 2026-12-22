// Lets the admin choose whose record the pages show, at the right end of the tab bar. Not rendered for a patient.
import { goTo, writeAddress } from '../services/navigate';

const EVERYONE = '*';

/** `address` is the current one. `canShowEveryone` adds a choice for all patients together. */
export default function PatientSelect({ patients, address, canShowEveryone }) {
  const known = patients.some((p) => p.mrn === address.mrn);
  const value = address.everyone ? EVERYONE : address.mrn;
  const change = (chosen) => goTo(writeAddress(
    chosen === EVERYONE
      ? { page: address.page, mrn: address.mrn, everyone: true }
      : { page: address.page, mrn: chosen },
    'admin',
  ));

  return (
    <select
      aria-label="Patient"
      value={value}
      onChange={(e) => change(e.target.value)}
      className="my-1 ml-auto w-56 max-w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-900 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300"
    >
      {!known && <option value={address.mrn}>{address.mrn}</option>}
      {canShowEveryone && <option value={EVERYONE}>Everyone</option>}
      {patients.map((p) => <option key={p.mrn} value={p.mrn}>{p.name}, {p.age}</option>)}
    </select>
  );
}
