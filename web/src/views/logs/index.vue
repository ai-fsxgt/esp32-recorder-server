<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRoute } from "vue-router";
import { getLogReports } from "@/api/recorder";
import { usePagedList } from "@/utils/usePagedList";
import { formatSize, formatTime } from "@/utils/format";

defineOptions({
  name: "Logs"
});

const route = useRoute();
const filters = reactive({
  device_id: (route.query.device_id as string) ?? ""
});
const { items, total, loading, pagination, load, search } = usePagedList(
  getLogReports,
  filters
);

const viewing = ref<{ name: string; text: string } | null>(null);

async function view(file: { file_name: string; url: string }) {
  const response = await fetch(file.url);
  viewing.value = { name: file.file_name, text: await response.text() };
}

onMounted(load);
</script>

<template>
  <el-card shadow="never">
    <el-form :inline="true" @submit.prevent="search">
      <el-form-item label="设备编号">
        <el-input v-model="filters.device_id" clearable />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" native-type="submit">查询</el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="items" border>
      <el-table-column label="上报时间" width="170">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column prop="device_id" label="设备编号" width="120" />
      <el-table-column prop="room_name" label="会议室" width="140" />
      <el-table-column prop="firmware_version" label="固件" width="80" />
      <el-table-column label="日志文件" min-width="320">
        <template #default="{ row }">
          <div v-for="file in row.files" :key="file.file_name">
            {{ file.file_name }}（{{ formatSize(file.size) }}）
            <el-button link type="primary" class="ml-2" @click="view(file)">
              查看
            </el-button>
            <el-link
              :href="file.url"
              :download="file.file_name"
              type="primary"
              class="ml-2"
            >
              下载
            </el-link>
          </div>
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
      :model-value="viewing !== null"
      :title="viewing?.name"
      width="80%"
      top="5vh"
      @close="viewing = null"
    >
      <pre class="log-text">{{ viewing?.text }}</pre>
    </el-dialog>
  </el-card>
</template>

<style scoped>
.log-text {
  max-height: 70vh;
  overflow: auto;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
}
</style>
