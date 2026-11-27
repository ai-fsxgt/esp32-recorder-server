import { type Ref, reactive, ref } from "vue";
import type { Page } from "@/api/recorder";

/** 带筛选条件的分页列表：filters 中为空的条件不会发给后端 */
export function usePagedList<T>(
  fetcher: (params: object) => Promise<Page<T>>,
  filters: Record<string, unknown>
) {
  const items = ref([]) as Ref<T[]>;
  const total = ref(0);
  const loading = ref(false);
  const pagination = reactive({ page: 1, page_size: 20 });

  async function load() {
    loading.value = true;
    try {
      const params = Object.fromEntries(
        Object.entries({ ...filters, ...pagination } as Record<
          string,
          unknown
        >).filter(
          ([, value]) => value !== "" && value !== null && value !== undefined
        )
      );
      const result = await fetcher(params);
      items.value = result.items;
      total.value = result.total;
    } finally {
      loading.value = false;
    }
  }

  function search() {
    pagination.page = 1;
    load();
  }

  return { items, total, loading, pagination, load, search };
}
