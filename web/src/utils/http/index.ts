import Axios, {
  type AxiosInstance,
  type AxiosRequestConfig,
  type CustomParamsSerializer
} from "axios";
import type { PureHttpError, RequestMethods } from "./types.d";
import { stringify } from "qs";
import { getToken, formatToken } from "@/utils/auth";
import { useUserStoreHook } from "@/store/modules/user";
import { message } from "@/utils/message";

const defaultConfig: AxiosRequestConfig = {
  baseURL: "/admin/api",
  timeout: 10000,
  headers: {
    Accept: "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "X-Requested-With": "XMLHttpRequest"
  },
  // 数组格式参数序列化（https://github.com/axios/axios/issues/5142）
  paramsSerializer: {
    serialize: stringify as unknown as CustomParamsSerializer
  }
};

class PureHttp {
  private static axiosInstance: AxiosInstance = Axios.create(defaultConfig);

  constructor() {
    PureHttp.axiosInstance.interceptors.request.use(config => {
      const data = getToken();
      if (data && config.url !== "/login") {
        if (data.expires <= Date.now()) {
          useUserStoreHook().logOut();
          return Promise.reject(new Axios.CanceledError("登录已过期"));
        }
        config.headers["Authorization"] = formatToken(data.accessToken);
      }
      return config;
    });

    PureHttp.axiosInstance.interceptors.response.use(
      response => response.data,
      (error: PureHttpError) => {
        if (Axios.isCancel(error)) return Promise.reject(error);
        const status = error.response?.status;
        if (status === 401 && error.config?.url !== "/login") {
          useUserStoreHook().logOut();
        }
        const detail = (error.response?.data as { detail?: unknown })?.detail;
        message(typeof detail === "string" ? detail : "请求失败，请稍后重试", {
          type: "error"
        });
        return Promise.reject(error);
      }
    );
  }

  public request<T>(
    method: RequestMethods,
    url: string,
    param?: AxiosRequestConfig,
    axiosConfig?: AxiosRequestConfig
  ): Promise<T> {
    return PureHttp.axiosInstance.request({
      method,
      url,
      ...param,
      ...axiosConfig
    });
  }

  public post<T>(
    url: string,
    params?: AxiosRequestConfig,
    config?: AxiosRequestConfig
  ): Promise<T> {
    return this.request<T>("post", url, params, config);
  }

  public get<T>(
    url: string,
    params?: AxiosRequestConfig,
    config?: AxiosRequestConfig
  ): Promise<T> {
    return this.request<T>("get", url, params, config);
  }
}

export const http = new PureHttp();
