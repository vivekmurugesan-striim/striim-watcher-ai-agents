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
