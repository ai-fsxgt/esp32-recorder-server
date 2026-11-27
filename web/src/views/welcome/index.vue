<script setup lang="ts">
import { onMounted, ref } from "vue";
import { type Dashboard, getDashboard } from "@/api/recorder";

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

onMounted(async () => {
  data.value = await getDashboard();
});
</script>

<template>
  <el-row :gutter="16">
    <el-col v-for="card in cards" :key="card.key" :xs="12" :sm="8" :lg="4">
      <el-card shadow="never" class="mb-4">
        <el-statistic :title="card.label" :value="data?.[card.key] ?? 0" />
      </el-card>
    </el-col>
  </el-row>
</template>
