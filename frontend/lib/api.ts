import type { Meta, ObsResponse, Profile } from "./types";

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
