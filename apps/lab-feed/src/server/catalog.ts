// Lab test catalog: the tests this feed accepts. Reference ranges are rough pediatric
// values for DEMO purposes only (synthetic data), not clinical reference intervals.
export interface TestDef { loinc: string; name: string; unit: string; ucum: string; low: number; high: number; panel: "CBC" | "BMP" }

export const TESTS: TestDef[] = [
  { loinc: "6690-2", name: "Leukocytes [#/volume] in Blood", unit: "10*3/uL", ucum: "10*3/uL", low: 5.0, high: 14.5, panel: "CBC" },
  { loinc: "718-7", name: "Hemoglobin [Mass/volume] in Blood", unit: "g/dL", ucum: "g/dL", low: 11.5, high: 15.5, panel: "CBC" },
  { loinc: "4544-3", name: "Hematocrit [Volume Fraction] of Blood", unit: "%", ucum: "%", low: 34, high: 45, panel: "CBC" },
  { loinc: "777-3", name: "Platelets [#/volume] in Blood", unit: "10*3/uL", ucum: "10*3/uL", low: 150, high: 450, panel: "CBC" },
  { loinc: "2951-2", name: "Sodium [Moles/volume] in Serum or Plasma", unit: "mmol/L", ucum: "mmol/L", low: 135, high: 145, panel: "BMP" },
  { loinc: "2823-3", name: "Potassium [Moles/volume] in Serum or Plasma", unit: "mmol/L", ucum: "mmol/L", low: 3.5, high: 5.0, panel: "BMP" },
  { loinc: "2075-0", name: "Chloride [Moles/volume] in Serum or Plasma", unit: "mmol/L", ucum: "mmol/L", low: 98, high: 107, panel: "BMP" },
  { loinc: "1963-8", name: "Bicarbonate [Moles/volume] in Serum or Plasma", unit: "mmol/L", ucum: "mmol/L", low: 20, high: 28, panel: "BMP" },
  { loinc: "3094-0", name: "Urea nitrogen [Mass/volume] in Serum or Plasma", unit: "mg/dL", ucum: "mg/dL", low: 5, high: 18, panel: "BMP" },
  { loinc: "2160-0", name: "Creatinine [Mass/volume] in Serum or Plasma", unit: "mg/dL", ucum: "mg/dL", low: 0.2, high: 0.8, panel: "BMP" },
  { loinc: "2345-7", name: "Glucose [Mass/volume] in Serum or Plasma", unit: "mg/dL", ucum: "mg/dL", low: 70, high: 110, panel: "BMP" },
];
export const byLoinc = new Map(TESTS.map(t => [t.loinc, t]));
export const PANELS = { CBC: { code: "58410-2", name: "CBC panel - Blood by Automated count" }, BMP: { code: "51990-0", name: "Basic metabolic panel - Blood" } } as const;