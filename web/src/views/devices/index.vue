<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessageBox } from "element-plus";
import {
  type Device,
  bindPocoKey,
  getDevices,
  unbindPocoKey
} from "@/api/recorder";
import { usePagedList } from "@/utils/usePagedList";
import { message } from "@/utils/message";
import { formatDuration, formatTime, recorderStateText } from "@/utils/format";

defineOptions({
  name: "Devices"
});

const router = useRouter();
const filters = reactive({ status: "", keyword: "" });
const { items, total, loading, pagination, load, search } = usePagedList(
  getDevices,
  filters
);

const pocoDevice = ref<Device | null>(null);
const apiKey = ref("");
const binding = ref(false);

function openPocoDialog(device: Device) {
  pocoDevice.value = device;
  apiKey.value = "";
}

async function onBind() {
  const key = apiKey.value.trim();
  if (!key) return;
  binding.value = true;
  try {
    await bindPocoKey(pocoDevice.value.device_id, { api_key: key });
  } finally {
    binding.value = false;
  }
  message("鉴权通过，已绑定", { type: "success" });
  pocoDevice.value = null;
  load();
}

async function onUnbind() {
  await ElMessageBox.confirm(
    "解绑后，该设备之后的会议将使用全局 Poco 账号，确定解绑吗？",
    "解绑",
    { type: "warning" }
  );
  await unbindPocoKey(pocoDevice.value.device_id);
  message("已解绑", { type: "success" });
  pocoDevice.value = null;
  load();
}

onMounted(load);
</script>

<template>
  <el-card shadow="never">
    <el-form :inline="true" @submit.prevent="search">
      <el-form-item label="状态">
        <el-select v-model="filters.status" clearable class="w-28!">
          <el-option label="在线" value="online" />
          <el-option label="离线" value="offline" />
        </el-select>
      </el-form-item>
      <el-form-item label="关键字">
        <el-input
          v-model="filters.keyword"
          placeholder="设备编号 / 会议室"
          clearable
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" native-type="submit">查询</el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column prop="device_id" label="设备编号" min-width="120" />
      <el-table-column prop="room_name" label="会议室" min-width="120" />
      <el-table-column label="状态" width="80">
        <template #default="{ row }">
          <el-tag :type="row.online ? 'success' : 'info'">
            {{ row.online ? "在线" : "离线" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="录音" width="400">
        <template #default="{ row }">
          {{ recorderStateText[row.recorder_state] ?? "-" }}
          <span v-if="row.recorder_state !== 'idle' && row.recording_sec">
            {{ formatDuration(row.recording_sec) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column prop="firmware_version" label="固件" width="80" />
      <el-table-column prop="ip" label="IP" width="130" />
      <el-table-column label="信号" width="90">
        <template #default="{ row }">
          {{ row.rssi === null ? "-" : `${row.rssi} dBm` }}
        </template>
      </el-table-column>
      <el-table-column label="SD 剩余" width="120">
        <template #default="{ row }">
          <template v-if="row.sd_total_mb">
            {{ (row.sd_free_mb / 1024).toFixed(1) }} /
            {{ (row.sd_total_mb / 1024).toFixed(1) }} GB
          </template>
          <template v-else>-</template>
        </template>
      </el-table-column>
      <el-table-column label="运行时长" width="300">
        <template #default="{ row }">
          {{ formatDuration(row.uptime_sec) }}
        </template>
      </el-table-column>
      <el-table-column prop="reset_reason" label="上次重启原因" width="120" />
      <el-table-column label="Poco 账号" width="100">
        <template #default="{ row }">
          <el-tag :type="row.poco_bound ? 'primary' : 'info'">
            {{ row.poco_bound ? "已绑定" : "全局" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="最后在线" width="170">
        <template #default="{ row }">{{
          formatTime(row.last_seen_at)
        }}</template>
      </el-table-column>
      <el-table-column label="操作" width="220" fixed="right">
        <template #default="{ row }">
          <el-button
            link
            type="primary"
            @click="
              router.push({
                path: '/meetings/index',
                query: { device_id: row.device_id }
              })
            "
          >
            会议
          </el-button>
          <el-button
            link
            type="primary"
            @click="
              router.push({
                path: '/logs/index',
                query: { device_id: row.device_id }
              })
            "
          >
            日志
          </el-button>
          <el-button link type="primary" @click="openPocoDialog(row)">
            绑定账号
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-pagination
      v-model:current-page="pagination.page"
      v-model:page-size="pagination.page_size"
      class="mt-4 justify-end"
      :total="total"
      layout="total, sizes, prev, pager, next"
      @change="load"
    />

    <el-dialog
      v-if="pocoDevice"
      :model-value="true"
      :title="`${pocoDevice.device_id} · 绑定 Poco 账号`"
      width="480"
      @close="pocoDevice = null"
    >
      <p class="mb-4 text-sm text-gray-500">
        当前：{{ pocoDevice.poco_bound ? "已绑定独立账号" : "使用全局账号" }}
      </p>
      <el-form @submit.prevent="onBind">
        <el-form-item label="API Key">
          <el-input
            v-model="apiKey"
            type="password"
            show-password
            placeholder="输入 Poco API Key"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button v-if="pocoDevice.poco_bound" type="danger" @click="onUnbind">
          解绑
        </el-button>
        <el-button @click="pocoDevice = null">取消</el-button>
        <el-button type="primary" :loading="binding" @click="onBind">
          确定
        </el-button>
      </template>
    </el-dialog>
  </el-card>
</template>
