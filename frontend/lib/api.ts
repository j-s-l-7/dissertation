import type { CompanyFacets, CompanyPage, CompanyPrices, Meta, ObsResponse, Profile } from "./types";

// Same client shape as the Rebirth Assistant frontend. The API runs locally:
//   cd dissertation && ../venv/bin/python -m country_data serve
export const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000/api";

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    let message = res.statusText;
    try {
      const body = await res.json();
      message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(message || `Request failed (${res.status})`, res.status);
  }
  return res.json() as Promise<T>;
}

export const getMeta = () => api<Meta>("/meta");
export const getObs = (codes: string[], inr: boolean) =>
  api<ObsResponse>(`/obs?codes=${encodeURIComponent(codes.join(","))}&inr=${inr}`);
export const getProfile = (iso3: string) => api<Profile>(`/profile/${iso3}`);
export const exportUrl = (codes: string[], inr: boolean) =>
  `${API_BASE}/export.csv?codes=${encodeURIComponent(codes.join(","))}&inr=${inr}`;

export type CompanyQuery = Record<string, string[]> & { q?: string[] };
const qs = (f: Record<string, string[]>) =>
  Object.entries(f).filter(([, v]) => v.length).map(([k, v]) => `${k}=${encodeURIComponent(v.join(","))}`).join("&");
export const getCompanies = (f: Record<string, string[]>, sort: string, desc: boolean, limit: number, offset: number) =>
  api<CompanyPage>(`/companies?${qs(f)}&sort=${sort}&desc=${desc}&limit=${limit}&offset=${offset}`);
export const getCompanyFacets = (f: Record<string, string[]>) => api<CompanyFacets>(`/companies/facets?${qs(f)}`);
export const getCompanyPrices = (symbol: string, inr: boolean) =>
  api<CompanyPrices>(`/company/${encodeURIComponent(symbol)}/prices?inr=${inr}`);
