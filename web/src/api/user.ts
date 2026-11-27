import { http } from "@/utils/http";

export type LoginResult = {
  access_token: string;
  /** ISO 时间 */
  expires_at: string;
  username: string;
};

/** 登录 */
export const getLogin = (data: { username: string; password: string }) => {
  return http.request<LoginResult>("post", "/login", { data });
};
