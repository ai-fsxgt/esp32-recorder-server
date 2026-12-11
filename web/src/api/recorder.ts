import { http } from "@/utils/http";

export type Page<T> = { items: T[]; total: number };

export type Dashboard = {
  device_total: number;
  device_online: number;
  device_recording: number;
  meeting_today: number;
  meeting_failed: number;
  daily_meetings: { date: string; count: number }[];
  status_counts: { status: string; count: number }[];
  firmware_counts: { version: string; count: number }[];
};

export type Device = {
  device_id: string;
  room_name: string;
  online: boolean;
  firmware_version: string;
  ip: string | null;
  rssi: number | null;
  uptime_sec: number | null;
  reset_reason: string | null;
  recorder_state: string | null;
  recording_sec: number | null;
  sd_total_mb: number | null;
  sd_free_mb: number | null;
  poco_bound: boolean;
  first_seen_at: string;
  last_seen_at: string;
};

export type Room = {
  id: number;
  name: string;
  auto_push: boolean;
  device_count: number;
  member_count: number;
  created_at: string;
};

export type RoomMember = {
  user_id: number;
  name: string;
  job_number: string;
  source: "scan" | "admin";
  created_at: string;
};

export type Meeting = {
  id: number;
  room_id: number;
  room_name: string;
  device_id: string;
  file_name: string;
  started_at: string;
  duration_sec: number;
  wav_size: number | null;
  status: string;
  error_message: string | null;
  scan_url: string;
  audio_url: string | null;
};

export type LogReport = {
  id: number;
  device_id: string;
  room_name: string;
  firmware_version: string;
  created_at: string;
  files: { file_name: string; size: number; url: string }[];
};

export type Firmware = {
  chip_rev: number;
  version: string;
  size: number;
  note: string;
  created_at: string;
  url: string;
};

export const getDashboard = () => http.get<Dashboard>("/dashboard");

export const getDevices = (params: object) =>
  http.get<Page<Device>>("/devices", { params });

export const bindPocoKey = (deviceId: string, data: { api_key: string }) =>
  http.request("put", `/devices/${deviceId}/poco-key`, { data });

export const unbindPocoKey = (deviceId: string) =>
  http.request("delete", `/devices/${deviceId}/poco-key`);

export const getRooms = (params: object) =>
  http.get<Page<Room>>("/rooms", { params });

export const updateRoom = (id: number, data: { auto_push: boolean }) =>
  http.request("patch", `/rooms/${id}`, { data });

export const getRoomMembers = (roomId: number, params: object) =>
  http.get<Page<RoomMember>>(`/rooms/${roomId}/members`, { params });

export const addRoomMember = (
  roomId: number,
  data: { job_number: string; name: string }
) => http.post(`/rooms/${roomId}/members`, { data });

export const removeRoomMember = (roomId: number, userId: number) =>
  http.request("delete", `/rooms/${roomId}/members/${userId}`);

export const getMeetings = (params: object) =>
  http.get<Page<Meeting>>("/meetings", { params });

export const retryMeeting = (id: number) => http.post(`/meetings/${id}/retry`);

export const getLogReports = (params: object) =>
  http.get<Page<LogReport>>("/log-reports", { params });

export const getFirmware = () => http.get<Firmware[]>("/firmware");

export const uploadFirmware = (data: FormData) =>
  http.post<{ chip_rev: number }>(
    "/firmware",
    { data, headers: { "Content-Type": "multipart/form-data" } },
    { timeout: 300000 }
  );
