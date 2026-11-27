<script setup lang="ts">
import { onMounted, reactive } from "vue";
import { useRouter } from "vue-router";
import { getRooms } from "@/api/recorder";
import { usePagedList } from "@/utils/usePagedList";
import { formatTime } from "@/utils/format";

defineOptions({
  name: "Rooms"
});

const router = useRouter();
const filters = reactive({ keyword: "" });
const { items, total, loading, pagination, load, search } = usePagedList(
  getRooms,
  filters
);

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
      <el-table-column label="二维码地址" min-width="280">
        <template #default="{ row }">
          <el-link :href="row.url" target="_blank" type="primary">
            {{ row.url }}
          </el-link>
          <el-button v-copy="row.url" link type="primary" class="ml-2">
            复制
          </el-button>
        </template>
      </el-table-column>
      <el-table-column label="创建时间" width="170">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="90" fixed="right">
        <template #default="{ row }">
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
  </el-card>
</template>
