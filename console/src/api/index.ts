// API 出口:默认走 mock;已接后端的函数显式从 real 覆盖(explicit re-export 优先于 export *)。
export * from './mock';
export {
  fetchProjects, createProject, updateProject, fetchDashboard, fetchDatasources, fetchForms,
  fetchCapabilityStatus, fetchCapabilityList, setCapability,
  fetchTables, fetchTable, fetchFields, fetchFolders,
  fetchBackupVersions, previewRollback, executeRollback,
  fetchSubmissions, fetchSubmissionDetail,
  reviewSubmission, writebackSubmission, undoWritebackSubmission,
  fetchFormBatches, fetchBatchDetail, reviewBatch, writebackBatch,
  createDatasource, updateDatasource, deleteDatasource,
  testDatasourceConnection, testExistingDatasource, fetchManagedCount,
  fetchFormDesign, fetchAvailableColumns, saveFormDesign,
  fetchDatabases, fetchRemoteTables, onboardTables,
  fetchTasks, fetchTaskProgress, createTask, updateTaskStatus, remindTask,
  fetchTableData, inlineUpdateRows, deleteTableRows, fetchMaxPk, batchInsertRows,
  exportTableTemplate, clearTable,
  createBatchExportTask, fetchExportTaskStatus, downloadExportTask,
  moveTableToFolder, createFolder, updateFolder, deleteFolder,
  updateTableConfig, updateField, syncTableFields,
  importTemplateUpload, fetchImportDiff, importWriteback,
  batchImportValidate, batchImportConfirm,
  fetchFormRows, submitFormFill, createForm,
} from './real';
