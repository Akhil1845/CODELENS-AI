import {
  AgentDefinition,
  GeneratorTemplateDefinition,
  ServiceDefinition,
} from '../types';

export const STATIC_SERVICES: ServiceDefinition[] = [
  { id: 'api', name: 'API' },
  { id: 'postgres', name: 'PostgreSQL' },
  { id: 'redis', name: 'Redis' },
  { id: 'chromadb', name: 'ChromaDB' },
];

export const STATIC_AGENTS: AgentDefinition[] = [
  {
    id: 'runtime-verifier',
    name: 'Runtime verifier',
    description: 'Verifies live service behavior against indexed source definitions.',
  },
  {
    id: 'source-confirmation',
    name: 'Source confirmation',
    description: 'Confirms repository routes, handlers, and dependencies match source files.',
  },
  {
    id: 'dependency-scanner',
    name: 'Dependency scanner',
    description: 'Inspects declared packages and highlights outdated or flagged modules.',
  },
  {
    id: 'schema-documenter',
    name: 'Schema documenter',
    description: 'Extracts request and response schema references from scanned services.',
  },
];

export const STATIC_GENERATOR_TEMPLATES: GeneratorTemplateDefinition[] = [
  {
    id: 'api-client-wrapper',
    name: 'API client wrapper',
    target: 'TypeScript',
    description: 'Typed client wrapper generated from the selected project API definitions.',
  },
  {
    id: 'verification-test',
    name: 'Verification test',
    target: 'Pytest',
    description: 'Endpoint verification checks derived from repository routes and schemas.',
  },
  {
    id: 'scan-manifest',
    name: 'Scan manifest',
    target: 'YAML',
    description: 'Repository scanning profile with path exclusions and verification targets.',
  },
];
