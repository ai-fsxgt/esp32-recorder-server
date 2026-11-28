<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useDark, useECharts } from "@pureadmin/utils";
import { type Dashboard, getDashboard } from "@/api/recorder";
import { meetingStatusText } from "@/utils/format";

defineOptions({
  name: "Welcome"
});

const data = ref<Dashboard>();

const cards = [
  { key: "device_total", label: "设备总数" },
  { key: "device_online", label: "在线设备" },
  { key: "device_recording", label: "正在录音" },
  { key: "meeting_today", label: "今日会议" },
  { key: "meeting_failed", label: "转写失败" }
] as const;

const { isDark } = useDark();
const theme = computed(() => (isDark.value ? "dark" : "light"));
const dailyChartRef = ref<HTMLDivElement>();
const statusChartRef = ref<HTMLDivElement>();
const firmwareChartRef = ref<HTMLDivElement>();
const dailyChart = useECharts(dailyChartRef, { theme });
const statusChart = useECharts(statusChartRef, { theme });
const firmwareChart = useECharts(firmwareChartRef, { theme });

function pieOptions(name: string, data: { name: string; value: number }[]) {
  return {
    backgroundColor: "transparent",
    tooltip: { trigger: "item" as const },
    legend: { bottom: 0 },
    series: [
      {
        name,
        type: "pie" as const,
        radius: ["45%", "70%"],
        center: ["50%", "42%"],
        label: { show: false },
        data
      }
    ]
  };
}

onMounted(async () => {
  data.value = await getDashboard();
  dailyChart.setOptions({
    backgroundColor: "transparent",
    tooltip: { trigger: "axis" },
    grid: { left: 40, right: 16, top: 16, bottom: 32 },
    xAxis: {
      type: "category",
      data: data.value.daily_meetings.map(item => item.date.slice(5))
    },
    yAxis: { type: "value", minInterval: 1 },
    series: [
      {
        name: "会议数",
        type: "bar",
        barMaxWidth: 32,
        data: data.value.daily_meetings.map(item => item.count)
      }
    ]
  });
  statusChart.setOptions(
    pieOptions(
      "会议状态",
      data.value.status_counts.map(item => ({
        name: meetingStatusText[item.status],
        value: item.count
      }))
    )
  );
  firmwareChart.setOptions(
    pieOptions(
      "固件版本",
      data.value.firmware_counts.map(item => ({
        name: item.version,
        value: item.count
      }))
    )
  );
});
</script>

<template>
  <div>
    <div class="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
      <el-card v-for="card in cards" :key="card.key" shadow="never">
        <el-statistic
          class="text-center"
          :title="card.label"
          :value="data?.[card.key] ?? 0"
        />
      </el-card>
    </div>
    <el-card shadow="never" header="近 14 天会议数" class="mt-4">
      <div ref="dailyChartRef" class="h-80" />
    </el-card>
    <div class="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
      <el-card shadow="never" header="会议状态分布">
        <div ref="statusChartRef" class="h-80" />
      </el-card>
      <el-card shadow="never" header="固件版本分布">
        <div ref="firmwareChartRef" class="h-80" />
      </el-card>
    </div>
  </div>
</template>
