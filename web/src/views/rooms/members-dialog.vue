<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessageBox } from "element-plus";
import {
  type Room,
  type RoomMember,
  addRoomMember,
  getRoomMembers,
  removeRoomMember
} from "@/api/recorder";
import { usePagedList } from "@/utils/usePagedList";
import { message } from "@/utils/message";
import { formatTime } from "@/utils/format";

const props = defineProps<{ room: Room }>();
const emit = defineEmits<{ close: []; changed: [] }>();

const { items, total, loading, pagination, load } = usePagedList(
  params => getRoomMembers(props.room.id, params),
  reactive({})
);

const form = reactive({ job_number: "", name: "" });
const adding = ref(false);

async function onAdd() {
  const data = { job_number: form.job_number.trim(), name: form.name.trim() };
  if (!data.job_number || !data.name) return;
  adding.value = true;
  try {
    await addRoomMember(props.room.id, data);
  } finally {
    adding.value = false;
  }
  message("已添加", { type: "success" });
  form.job_number = "";
  form.name = "";
  load();
  emit("changed");
}

async function onRemove(member: RoomMember) {
  await ElMessageBox.confirm(
    `确定把 ${member.name} 移出常驻名单吗？之后的会议不再推送给他。`,
    "移除",
    { type: "warning" }
  );
  await removeRoomMember(props.room.id, member.user_id);
  message("已移除", { type: "success" });
  load();
  emit("changed");
}

onMounted(load);
</script>

<template>
  <el-dialog
    :model-value="true"
    :title="`${room.name} · 常驻成员`"
    width="680"
    @close="emit('close')"
  >
    <el-alert
      v-if="!room.auto_push"
      type="warning"
      :closable="false"
      title="本会议室已关闭自动推送，名单中的成员暂时不会收到推送"
      class="mb-4"
    />
    <el-form :inline="true" @submit.prevent="onAdd">
      <el-form-item label="工号">
        <el-input
          v-model="form.job_number"
          placeholder="工号"
          clearable
          class="w-36!"
        />
      </el-form-item>
      <el-form-item label="姓名">
        <el-input
          v-model="form.name"
          placeholder="钉钉里的姓名"
          clearable
          class="w-36!"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" native-type="submit" :loading="adding">
          添加
        </el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column prop="name" label="姓名" min-width="100" />
      <el-table-column prop="job_number" label="工号" min-width="100" />
      <el-table-column label="来源" width="90">
        <template #default="{ row }">
          {{ row.source === "scan" ? "扫码" : "手动添加" }}
        </template>
      </el-table-column>
      <el-table-column label="加入时间" width="170">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="80">
        <template #default="{ row }">
          <el-button link type="danger" @click="onRemove(row)">移除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-pagination
      v-model:current-page="pagination.page"
      v-model:page-size="pagination.page_size"
      class="mt-4 justify-end"
      :total="total"
      layout="total, prev, pager, next"
      @change="load"
    />
  </el-dialog>
</template>
