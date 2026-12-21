import { byLoinc } from "./catalog.js";

export interface ResultRow { id: number; patient_id: number; loinc: string; name: string; value_num: number | null; value_text: string | null; unit: string | null; ref_low: number | null; ref_high: number | null; flag: string | null; status: string; version: number; observed_at: string; filler_order?: string }
export interface PatientRow { id: number; mrn: string; family_name: string | null; given_name: string | null; birth_date: string | null; sex: string | null }

const INTERP: Record<string, string> = { N: "Normal", L: "Low", H: "High", LL: "Critical low", HH: "Critical high", A: "Abnormal" };
const SEX: Record<string, string> = { M: "male", F: "female", O: "other", U: "unknown" };

export function toFhirPatient(p: PatientRow) {
  return {
    resourceType: "Patient", id: String(p.id),
    identifier: [{ system: "urn:demo:mrn", value: p.mrn }],
    name: [{ family: p.family_name ?? undefined, given: p.given_name ? [p.given_name] : undefined }],
    gender: SEX[p.sex ?? ""] ?? "unknown",
    ...(p.birth_date ? { birthDate: p.birth_date } : {}),
  };
}

export function toFhirObservation(r: ResultRow) {
  const def = byLoinc.get(r.loinc);
  const obs: any = {
    resourceType: "Observation", id: String(r.id),
    meta: { versionId: String(r.version) },
    status: r.status === "C" ? "corrected" : "final",
    category: [{ coding: [{ system: "http://terminology.hl7.org/CodeSystem/observation-category", code: "laboratory", display: "Laboratory" }] }],
    code: { coding: [{ system: "http://loinc.org", code: r.loinc, display: def?.name ?? r.name }], text: r.name },
    subject: { reference: `Patient/${r.patient_id}` },
    effectiveDateTime: r.observed_at,
  };
  if (r.value_num != null) obs.valueQuantity = { value: r.value_num, unit: r.unit ?? undefined, system: "http://unitsofmeasure.org", code: def?.ucum ?? r.unit ?? undefined };
  else if (r.value_text != null) obs.valueString = r.value_text;
  if (r.flag) obs.interpretation = [{ coding: [{ system: "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation", code: r.flag, display: INTERP[r.flag] }] }];
  if (r.ref_low != null && r.ref_high != null && def)
    obs.referenceRange = [{ low: { value: r.ref_low, unit: r.unit, system: "http://unitsofmeasure.org", code: def.ucum }, high: { value: r.ref_high, unit: r.unit, system: "http://unitsofmeasure.org", code: def.ucum } }];
  return obs;
}

// Structural checks for the Observation profile we emit. This is NOT the official FHIR validator;
// it guards the invariants this service relies on (required elements, code systems, value[x]).
export function validateObservation(o: any): string[] {
  const errs: string[] = [];
  if (o.resourceType !== "Observation") errs.push("resourceType must be Observation");
  if (!["registered", "preliminary", "final", "amended", "corrected", "cancelled", "entered-in-error", "unknown"].includes(o.status)) errs.push("status is invalid");
  const c = o.code?.coding?.[0];
  if (c?.system !== "http://loinc.org" || !/^\d{1,5}-\d$/.test(c?.code ?? "")) errs.push("code must be a LOINC coding");
  if (!/^Patient\/\d+$/.test(o.subject?.reference ?? "")) errs.push("subject must reference a Patient");
  if (!o.effectiveDateTime || Number.isNaN(Date.parse(o.effectiveDateTime))) errs.push("effectiveDateTime must be a valid date-time");
  const vals = ["valueQuantity", "valueString"].filter(k => o[k] !== undefined);
  if (vals.length !== 1) errs.push("exactly one value[x] is required");
  if (o.valueQuantity && (typeof o.valueQuantity.value !== "number" || o.valueQuantity.system !== "http://unitsofmeasure.org")) errs.push("valueQuantity needs a numeric value and UCUM system");
  return errs;
}