// Lets the admin choose whose record the pages show, at the right end of the tab bar. Not rendered for a patient.
import SearchMenu from './SearchMenu';
import { goTo, writeAddress } from '../services/navigate';

const EVERYONE = '*';

/** `address` is the current one. `canShowEveryone` adds a choice for all patients together. */
export default function PatientSelect({ patients, address, canShowEveryone }) {
  const known = patients.some((p) => p.mrn === address.mrn);
  const value = address.everyone ? EVERYONE : address.mrn;
  const all = [
    ...(canShowEveryone ? [{ value: EVERYONE, text: 'Everyone', detail: 'All patients together' }] : []),
    ...(known ? [] : [{ value: address.mrn, text: address.mrn }]),
    ...patients.map((p) => ({ value: p.mrn, text: p.name, detail: `${p.age} years old`, age: p.age })),
  ];
  const chosen = all.find((o) => o.value === value) || all[0];

  return (
    <SearchMenu
      label="Patient"
      searchLabel="Search patients"
      noMatch="No patient matches."
      options={all}
      value={value}
      buttonText={chosen.age ? `${chosen.text}, ${chosen.age}` : chosen.text}
      onChoose={(picked) => goTo(writeAddress(
        picked === EVERYONE
          ? { page: address.page, mrn: address.mrn, everyone: true }
          : { page: address.page, mrn: picked },
        'admin',
      ))}
      className="my-1 ml-auto w-56 max-w-full"
      panelClassName="right-0 w-72"
    />
  );
}
