import dayjs from "dayjs";

export const meetingStatusText: Record<string, string> = {
  announced: "等待上传",
  uploaded: "等待处理",
  processing: "转码提交中",
  queued: "排队转写",
  transcribing: "转写中",
  summarizing: "生成纪要中",
  completed: "已完成",
  failed: "处理失败"
};

export const recorderStateText: Record<string, string> = {
  idle: "空闲",
  recording: "录音中",
  paused: "已暂停"
};

export function formatTime(value: string | null): string {
  return value ? dayjs(value).format("YYYY-MM-DD HH:mm:ss") : "-";
}

export function formatDuration(sec: number | null): string {
  if (sec === null) return "-";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}小时${m}分`;
  return m > 0 ? `${m}分${s}秒` : `${s}秒`;
}

export function formatSize(bytes: number | null): string {
  if (bytes === null) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
