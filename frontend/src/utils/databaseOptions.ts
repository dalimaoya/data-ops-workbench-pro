const SYSTEM_DATABASES = new Set(['information_schema', 'mysql', 'performance_schema', 'sys']);

export function getBusinessDatabases(databases: string[]): string[] {
  return databases.filter(name => !SYSTEM_DATABASES.has(name));
}

export function getPreferredDatabase(databases: string[], datasourceDefault?: string): string | undefined {
  if (datasourceDefault) return datasourceDefault;
  const businessDatabases = getBusinessDatabases(databases);
  return businessDatabases.length === 1 ? businessDatabases[0] : undefined;
}
