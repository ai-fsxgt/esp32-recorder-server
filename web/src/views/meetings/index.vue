<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRoute } from "vue-router";
import { ElMessageBox } from "element-plus";
import {
  type Meeting,
  type Room,
  getMeetings,
  getRooms,
  retryMeeting
} from "@/api/recorder";
import { usePagedList } from "@/utils/usePagedList";
import { message } from "@/utils/message";
import {
  formatDuration,
  formatSize,
  formatTime,
  meetingStatusText
} from "@/utils/format";

defineOptions({
  name: "Meetings"
});

const route = useRoute();
const filters = reactive({
  room_id: route.query.room_id ? Number(route.query.room_id) : null,
  device_id: (route.query.device_id as string) ?? "",
  status: "",
  start_date: "",
  end_date: ""
});
const { items, total, loading, pagination, load, search } = usePagedList(
  getMeetings,
  filters
);

const roomOptions = ref<Pick<Room, "id" | "name">[]>(
  route.query.room_id
    ? [
        {
          id: Number(route.query.room_id),
          name: route.query.room_name as string
        }
      ]
    : []
);
const roomSearching = ref(false);

async function searchRooms(keyword: string) {
  roomSearching.value = true;
  try {
    roomOptions.value = (await getRooms({ keyword })).items;
  } finally {
    roomSearching.value = false;
  }
}

const dateRange = ref<[string, string] | null>(null);

function onDateChange(value: [string, string] | null) {
  filters.start_date = value?.[0] ?? "";
  filters.end_date = value?.[1] ?? "";
}

const statusTagType: Record<string, "success" | "danger" | "info" | "primary"> =
  {
    completed: "success",
    failed: "danger",
    uploaded: "info"
  };

const playing = ref<Meeting | null>(null);

async function onRetry(meeting: Meeting) {
  await ElMessageBox.confirm("将重新转码并提交转写，确定重试吗？", "重试", {
    type: "warning"
  });
  await retryMeeting(meeting.id);
  message("已加入处理队列", { type: "success" });
  load();
}

onMounted(load);
</script>

<template>
  <el-card shadow="never">
    <el-form :inline="true" @submit.prevent="search">
      <el-form-item label="会议室">
        <el-select
          v-model="filters.room_id"
          filterable
          remote
          clearable
          placeholder="输入名称搜索"
          :remote-method="searchRooms"
          :loading="roomSearching"
          class="w-44!"
        >
          <el-option
            v-for="room in roomOptions"
            :key="room.id"
            :label="room.name"
            :value="room.id"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="设备编号">
        <el-input v-model="filters.device_id" clearable class="w-36!" />
      </el-form-item>
      <el-form-item label="状态">
        <el-select v-model="filters.status" clearable class="w-32!">
          <el-option
            v-for="(text, value) in meetingStatusText"
            :key="value"
            :label="text"
            :value="value"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="日期">
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          start-placeholder="开始"
          end-placeholder="结束"
          class="w-60!"
          @change="onDateChange"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" native-type="submit">查询</el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column label="开始时间" width="170">
        <template #default="{ row }">{{ formatTime(row.started_at) }}</template>
      </el-table-column>
      <el-table-column prop="room_name" label="会议室" min-width="120" />
      <el-table-column prop="device_id" label="设备编号" width="120" />
      <el-table-column label="时长" width="110">
        <template #default="{ row }">
          {{ formatDuration(row.duration_sec) }}
        </template>
      </el-table-column>
      <el-table-column label="录音大小" width="100">
        <template #default="{ row }">{{ formatSize(row.wav_size) }}</template>
      </el-table-column>
      <el-table-column label="状态" min-width="140">
        <template #default="{ row }">
          <el-tag :type="statusTagType[row.status] ?? 'primary'">
            {{ meetingStatusText[row.status] }}
          </el-tag>
          <el-tooltip
            v-if="row.error_message"
            :content="row.error_message"
            placement="top"
          >
            <span class="ml-2 text-red-500 cursor-help">原因</span>
          </el-tooltip>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="playing = row">播放</el-button>
          <el-link
            v-if="row.status === 'completed'"
            :href="row.view_url"
            target="_blank"
            type="primary"
            class="ml-3"
          >
            纪要
          </el-link>
          <el-button
            v-if="row.status === 'failed'"
            link
            type="danger"
            @click="onRetry(row)"
          >
            重试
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
      :model-value="playing !== null"
      :title="
        playing ? `${playing.room_name} ${formatTime(playing.started_at)}` : ''
      "
      width="480"
      destroy-on-close
      @close="playing = null"
    >
      <audio
        v-if="playing"
        :src="playing.audio_url"
        controls
        autoplay
        class="w-full"
      />
    </el-dialog>
  </el-card>
</template>
