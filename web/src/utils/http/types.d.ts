import type { Method, AxiosError } from "axios";

export type RequestMethods = Extract<
  Method,
  "get" | "post" | "put" | "delete" | "patch" | "option" | "head"
>;

export type PureHttpError = AxiosError;
