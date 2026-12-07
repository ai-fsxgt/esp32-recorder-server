<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import type { FormInstance, FormRules, UploadRawFile } from "element-plus";
import { type Firmware, getFirmware, uploadFirmware } from "@/api/recorder";
import { message } from "@/utils/message";
import { formatSize, formatTime } from "@/utils/format";

defineOptions({
  name: "Firmware"
});

const releases = ref<Firmware[]>([]);
const loading = ref(false);

// Releases come newest first, and versions only rise within a chip revision.
function isLatest(row: Firmware, index: number) {
  return releases.value.findIndex(r => r.chip_rev === row.chip_rev) === index;
}

async function load() {
  loading.value = true;
  try {
    releases.value = await getFirmware();
  } finally {
    loading.value = false;
  }
}

const dialogVisible = ref(false);
const uploading = ref(false);
const formRef = ref<FormInstance>();
const form = reactive<{
  version: string;
  note: string;
  file: UploadRawFile | null;
}>({
  version: "",
  note: "",
  file: null
});
const rules: FormRules = {
  version: [
    { required: true, message: "请输入版本号", trigger: "blur" },
    {
      pattern: /^\d+\.\d+\.\d+$/,
      message: "格式为 主版本.次版本.修订号，例如 1.2.0",
      trigger: "blur"
    }
  ],
  file: [{ required: true, message: "请选择固件文件", trigger: "change" }]
};

function openDialog() {
  form.version = "";
  form.note = "";
  form.file = null;
  dialogVisible.value = true;
}

async function submit() {
  await formRef.value.validate();
  const data = new FormData();
  data.append("version", form.version);
  data.append("note", form.note);
  data.append("file", form.file);
  uploading.value = true;
  let chipRev: number;
  try {
    chipRev = (await uploadFirmware(data)).chip_rev;
  } finally {
    uploading.value = false;
  }
  message(`上传成功，已识别为 v${chipRev}.x 芯片固件，设备检查更新时即可获取`, {
    type: "success"
  });
  dialogVisible.value = false;
  load();
}

onMounted(load);
</script>

<template>
  <el-card shadow="never">
    <div class="mb-4 flex items-center justify-between">
      <span class="text-gray-500">
        v1.x 和 v3.x
        芯片的固件分开管理，上传时自动识别芯片版本；设备检查更新时获取本芯片版本号最高的固件，同一芯片新上传的版本号必须高于现有版本。
      </span>
      <el-button type="primary" @click="openDialog">上传固件</el-button>
    </div>

    <el-table v-loading="loading" :data="releases" border>
      <el-table-column label="芯片" width="80">
        <template #default="{ row }">v{{ row.chip_rev }}.x</template>
      </el-table-column>
      <el-table-column label="版本" width="120">
        <template #default="{ row, $index }">
          {{ row.version }}
          <el-tag v-if="isLatest(row, $index)" type="success" class="ml-2">
            最新
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="大小" width="110">
        <template #default="{ row }">{{ formatSize(row.size) }}</template>
      </el-table-column>
      <el-table-column prop="note" label="说明" min-width="200" />
      <el-table-column label="上传时间" width="170">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="90">
        <template #default="{ row }">
          <el-link :href="row.url" type="primary">下载</el-link>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" title="上传固件" width="480">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="80">
        <el-form-item label="版本号" prop="version">
          <el-input v-model="form.version" placeholder="例如 1.2.0" />
        </el-form-item>
        <el-form-item label="固件文件" prop="file">
          <el-upload
            :auto-upload="false"
            :limit="1"
            accept=".bin"
            :on-change="uploadFile => (form.file = uploadFile.raw)"
            :on-remove="() => (form.file = null)"
          >
            <el-button>选择 .bin 文件</el-button>
          </el-upload>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="form.note" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="uploading" @click="submit">
          上传
        </el-button>
      </template>
    </el-dialog>
  </el-card>
</template>
