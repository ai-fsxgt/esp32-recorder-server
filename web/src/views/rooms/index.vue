<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { type Room, getRooms, updateRoom } from "@/api/recorder";
import { usePagedList } from "@/utils/usePagedList";
import { message } from "@/utils/message";
import { formatTime } from "@/utils/format";
import MembersDialog from "./members-dialog.vue";

defineOptions({
  name: "Rooms"
});

const router = useRouter();
const filters = reactive({ keyword: "" });
const { items, total, loading, pagination, load, search } = usePagedList(
  getRooms,
  filters
);

const memberRoom = ref<Room | null>(null);

async function onToggleAutoPush(room: Room, value: boolean) {
  await updateRoom(room.id, { auto_push: value });
  room.auto_push = value;
  message(value ? "已开启自动推送" : "已关闭自动推送", { type: "success" });
}

onMounted(load);
</script>

<template>
  <el-card shadow="never">
    <el-form :inline="true" @submit.prevent="search">
      <el-form-item label="会议室">
        <el-input v-model="filters.keyword" placeholder="名称" clearable />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" native-type="submit">查询</el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column prop="name" label="会议室" min-width="140" />
      <el-table-column prop="device_count" label="设备数" width="90" />
      <el-table-column width="110">
        <template #header>
          自动推送
          <el-tooltip
            content="开启后，在本会议室扫过码的人会加入常驻名单，以后每场会议都推送给他们。公共会议室建议关闭。"
            placement="top"
          >
            <span class="cursor-help text-gray-400">ⓘ</span>
          </el-tooltip>
        </template>
        <template #default="{ row }">
          <el-switch
            :model-value="row.auto_push"
            @change="value => onToggleAutoPush(row, value as boolean)"
          />
        </template>
      </el-table-column>
      <el-table-column prop="member_count" label="常驻成员" width="100" />
      <el-table-column label="创建时间" width="170">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="130" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="memberRoom = row">
            成员
          </el-button>
          <el-button
            link
            type="primary"
            @click="
              router.push({
                path: '/meetings/index',
                query: { room_id: row.id, room_name: row.name }
              })
            "
          >
            会议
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

    <MembersDialog
      v-if="memberRoom"
      :room="memberRoom"
      @close="memberRoom = null"
      @changed="load"
    />
  </el-card>
</template>
