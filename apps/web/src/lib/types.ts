export type DataSourceKind = "bigquery" | "postgres";

export interface BigQueryConfig {
  project_id: string;
  dataset: string;
}

export interface PostgresConfig {
  host: string;
  port: number;
  database: string;
  user: string;
  schema: string;
}

export type DataSourceConfig = BigQueryConfig | PostgresConfig;

export interface DataSource {
  id: string;
  name: string;
  kind: DataSourceKind;
  config: DataSourceConfig;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface DataSourceCreate {
  name: string;
  kind: DataSourceKind;
  config: DataSourceConfig;
  credentials: string;
  is_default: boolean;
}

export interface TestConnectionResult {
  success: boolean;
  detail: string;
}

export interface TablesResponse {
  tables: string[];
}

export type ProviderKind = "anthropic" | "openai" | "google" | "azure_openai" | "ollama";

export interface AIProvider {
  id: string;
  name: string;
  kind: ProviderKind;
  default_model: string;
  base_url: string | null;
  api_key_masked: string | null;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface AIProviderCreate {
  name: string;
  kind: ProviderKind;
  default_model: string;
  base_url?: string | null;
  api_key?: string | null;
  is_default: boolean;
}

export interface Agent {
  id: string;
  key: string;
  name: string;
  category: string;
  enabled: boolean;
  schedule_cron: string;
  data_source_id: string | null;
  ai_provider_id: string | null;
  model: string | null;
  budget_usd: number | null;
  params: Record<string, unknown>;
  is_registered: boolean;
  created_at: string;
  updated_at: string;
}

export interface AgentUpdate {
  enabled?: boolean;
  schedule_cron?: string;
  data_source_id?: string | null;
  ai_provider_id?: string | null;
  model?: string | null;
  budget_usd?: number | null;
}

export type AgentRunStatus = "running" | "success" | "error";

export interface AgentRun {
  id: string;
  agent_id: string;
  status: AgentRunStatus;
  started_at: string;
  finished_at: string | null;
  tokens_used: number | null;
  bytes_scanned: number | null;
  cost_estimate_usd: number | null;
  error: string | null;
}

export type Severity = "critical" | "warning" | "info";
export type FindingStatus = "new" | "ack" | "snoozed" | "resolved";

export interface Finding {
  id: string;
  agent_run_id: string;
  severity: Severity;
  entity_type: string;
  entity_name: string;
  title: string;
  summary: string;
  recommended_action: string | null;
  evidence: Record<string, unknown>;
  status: FindingStatus;
  created_at: string;
  updated_at: string;
}
