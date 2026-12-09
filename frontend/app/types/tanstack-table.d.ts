import '@tanstack/vue-table'

declare module '@tanstack/vue-table' {
  // Column definitions in config/tableColumns.ts pass per-column classes to data-table.vue.
  // Merged declarations must repeat the original type parameters, used or not.
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData, TValue> {
    columnClass?: string
  }
}
