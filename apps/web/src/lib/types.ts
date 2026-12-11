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

export interface DataSourceUpdate {
  name?: string;
  config?: DataSourceConfig;
  /** Omit to keep the stored credential. */
  credentials?: string;
  is_default?: boolean;
}

export interface TestConnectionResult {
  success: boolean;
  detail: string;
  /** striim_mon_* tables the connection can see; null when it failed. */
  striim_tables: number | null;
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
  description: string;
  how_it_works: string[];
  reads_tables: string[];
  ai_usage: string;
  parameters: AgentParameter[];
  trigger_on_new_findings: boolean;
  next_run_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AgentParameter {
  name: string;
  default: unknown;
  description: string;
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
  agent_id: string;
  agent_run_id: string;
  severity: Severity;
  kind: FindingKind;
  entity_type: string;
  entity_name: string;
  title: string;
  summary: string;
  recommended_action: string | null;
  evidence: Record<string, unknown>;
  status: FindingStatus;
  occurrence_count: number;
  last_seen_at: string;
  created_at: string;
  updated_at: string;
}

export type FindingKind = "alert" | "insight";

export interface FindingsSummary {
  open_by_severity: Record<Severity, number>;
  open_by_entity_type: Record<string, number>;
  open_by_kind: Record<FindingKind, number>;
  /** Agent id → open findings by severity; agents with none are absent. */
  open_by_agent: Record<string, Record<Severity, number>>;
}

/** One warehouse query an agent or follow-up answer ran, kept as evidence. */
export interface QueryEvidence {
  id: string;
  sql: string;
  purpose: string;
  row_count: number;
  columns: string[];
  sample_rows: Record<string, unknown>[];
  error: string | null;
}

export interface FindingQuestion {
  id: string;
  finding_id: string;
  question: string;
  answer: string | null;
  status: "pending" | "answered" | "error";
  error: string | null;
  evidence: { queries?: QueryEvidence[] };
  cost_estimate_usd: number | null;
  created_at: string;
  answered_at: string | null;
}

export interface PipelinePath {
  source_name: string | null;
  source_type: string | null;
  target_app: string | null;
  target_name: string | null;
  target_type: string | null;
  avg_lee_minutes: number | null;
}

export interface PipelineApp {
  app_name: string;
  status: string | null;
  is_backpressured: boolean | null;
  total_input: number | null;
  total_output: number | null;
  deployment_on: string | null;
  latest_activity: string | null;
  paths: PipelinePath[];
}

export interface PipelinesResponse {
  as_of: string | null;
  unavailable_tables: string[];
  applications: PipelineApp[];
}

export interface ThroughputPoint {
  batchdate: string;
  status: string | null;
  is_backpressured: boolean | null;
  total_input: number | null;
  total_output: number | null;
}

export interface LatencySeries {
  source_name: string | null;
  target_name: string | null;
  points: { batchdate: string; avg_lee_minutes: number | null }[];
}

export interface PipelineHistory {
  app_name: string;
  hours: number;
  throughput: ThroughputPoint[];
  latency: LatencySeries[];
}

export interface ConnectorTypeUsage {
  connector_type: string;
  role: "source" | "target";
  component_count: number;
  app_count: number;
}

export interface ConnectorComponent {
  app_name: string;
  component_name: string;
  role: "source" | "target";
  connector_type: string | null;
  event_rate: number | null;
  cpu_rate: number | null;
  read_lag_minutes: number | null;
  source_freshness_minutes: number | null;
  discarded_events: number | null;
}

export interface ConnectorUsageResponse {
  as_of: string | null;
  hours: number;
  unavailable_tables: string[];
  types: ConnectorTypeUsage[];
  components: ConnectorComponent[];
}

export interface LatencyTrendPoint {
  batchdate: string;
  avg_lee_minutes: number | null;
  max_lee_minutes: number | null;
  paths: number;
}

export interface LatencyTrend {
  hours: number;
  unavailable_tables: string[];
  points: LatencyTrendPoint[];
}

export interface NodePoint {
  batchdate: string;
  cpu_percent: number | null;
  free_mem_bytes: number | null;
}

export interface NodeSummary {
  node_name: string;
  striim_version: string | null;
  uptime: string | null;
  cpu_percent: number | null;
  free_mem_bytes: number | null;
  points: NodePoint[];
}

export interface NodesResponse {
  as_of: string | null;
  hours: number;
  unavailable_tables: string[];
  nodes: NodeSummary[];
  memory: { name: string; value_bytes: number | null }[];
  disks: { mount: string; used_bytes: number | null; total_bytes: number | null; usable_bytes: number | null }[];
}

export type ChatScope = "findings" | "agents" | "pipelines" | "resources" | "connectors";

export interface ChatConversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  question: string;
  scopes: ChatScope[];
  finding_id: string | null;
  finding_title: string | null;
  answer: string | null;
  status: "pending" | "answered" | "error";
  error: string | null;
  /** queries: warehouse queries behind the answer; context: one line per topic sent to the model. */
  evidence: { queries?: QueryEvidence[]; context?: string[] };
  cost_estimate_usd: number | null;
  created_at: string;
  answered_at: string | null;
}
