// The lab charts' helpers, with types. They are written in JavaScript.
import * as tools from '../components/patient/chartTools';

export const scale = tools.scale as unknown as (domain: [number, number], range: [number, number]) => (value: number) => number;
export const ticks = tools.ticks as unknown as (from: number, to: number, count?: number) => number[];
export const path = tools.path as unknown as (points: [number, number][]) => string;
export const useWidth = tools.useWidth as unknown as () => [(element: HTMLDivElement | null) => void, number];
