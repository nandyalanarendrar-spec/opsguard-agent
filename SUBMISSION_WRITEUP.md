# 🛡️ OpsGuard Submission Write-up

## 1. Problem Statement
In modern cloud operations, site reliability engineers (SREs) and system administrators are frequently overwhelmed by server alerts and raw log outputs. Responding to these incidents manually is error-prone, time-consuming, and dangerous:
- **Triage Delay:** Investigating logs manually increases the Mean Time to Resolution (MTTR).
- **Execution Errors:** Executing diagnostics or remediation commands manually can lead to typos or unintended consequences (e.g. rebooting the wrong system).
- **Security & Compliance Risks:** Direct terminal access can expose sensitive credentials, leak PII in system logs, or allow unauthorized commands to run on production environments without audit trails.

**OpsGuard** addresses these problems by providing an automated, secure, and intelligent multi-agent triage system that translates raw logs into diagnostic assessments, suggests recovery actions, checks inputs for safety, and holds a strict human approval gate for production system modifications.

---

## 2. Solution Architecture
The OpsGuard architecture uses a deterministic workflow graph that coordinates specialized AI sub-agents and retrieves system metrics securely using the Model Context Protocol (MCP).

```mermaid
graph TD
    START -->|User Query| SC[Security Checkpoint]
    
    SC -->|Secure| ORC[Orchestrator Node]
    SC -->|Insecure| SVH[Security Violation Handler]
    
    subgraph Multi-Agent Diagnostics
        ORC -->|AgentTool| AA[Analyzer Agent]
        ORC -->|AgentTool| RA[Remediation Agent]
        AA -->|Queries Logs| MCP[MCP Server]
        RA -->|Checks Status| MCP
    end
    
    ORC -->|Diagnostics & Proposed Fix| HAC[Human Approval Check]
    
    HAC -->|Approved / Non-Prod Auto-Approve| ER[Execute Remediation]
    HAC -->|Denied / Aborted| FO[Final Output]
    
    ER --> FO
    SVH --> FO
    
    classDef security fill:#d9534f,stroke:#d9534f,color:#fff;
    classDef human fill:#337ab7,stroke:#337ab7,color:#fff;
    class SC security;
    class HAC human;
```

---

## 3. Concepts Used

This project utilizes key primitives of the **Google Agent Development Kit (ADK)** and the **Model Context Protocol (MCP)**:

* **ADK 2.0 Workflow Graph:** Implemented in [app/agent.py](file:///c:/Users/nandy/OneDrive/Desktop/adk-workspace/opsguard-agent/app/agent.py#L254-L268). The control flow between validation, sub-agent execution, approval checks, and remediation execution is modeled using a stateful directed graph.
* **LlmAgent:** Implemented in [app/agent.py](file:///c:/Users/nandy/OneDrive/Desktop/adk-workspace/opsguard-agent/app/agent.py#L48-L82). We define three specialized agents: `analyzer_agent` (diag analysis), `remediation_agent` (command suggestion), and `orchestrator_agent` (coordination).
* **AgentTool:** Implemented in [app/agent.py](file:///c:/Users/nandy/OneDrive/Desktop/adk-workspace/opsguard-agent/app/agent.py#L80). The `orchestrator_agent` uses `AgentTool` definitions to dynamically delegate tasks to `analyzer_agent` and `remediation_agent`.
* **MCP Server:** Implemented in [app/mcp_server.py](file:///c:/Users/nandy/OneDrive/Desktop/adk-workspace/opsguard-agent/app/mcp_server.py). The server uses `FastMCP` to expose tools for reading logs, checking statuses, and simulating service restarts.
* **Security Checkpoint:** Implemented as a FunctionNode in [app/agent.py](file:///c:/Users/nandy/OneDrive/Desktop/adk-workspace/opsguard-agent/app/agent.py#L86-L155). This node scrubs IP addresses and API keys, intercepts prompt injections, blocks restricted commands, and writes JSON audit trails.
* **Agents CLI:** Scaffolding, dependency pinning in `pyproject.toml`, and Makefile targets are used to establish a repeatable sandbox environment.

---

## 4. Security Design
OpsGuard operates with "security-by-default" across four distinct layers:
1. **PII Redaction:** A regex pre-filter scans all incoming text. Any IP address (e.g. `192.168.1.15`) or Gemini API key pattern (starting with `AIzaSy`) is redacted into `[REDACTED_IP]` or `[REDACTED_API_KEY]`.
2. **Prompt Injection Mitigation:** Keyword scanning detects adversarial instructions (e.g. `ignore previous instructions`), immediately rerouting the flow to a restricted handler that blocks model invocation.
3. **Domain-Specific Administrative Control:** The checkpoint rejects commands containing dangerous string patterns such as `rm -rf`, `wipe disk`, or `drop database` before the query can reach the diagnostic agents.
4. **Structured Audit Log:** Each lifecycle decision outputs a structured JSON log to standard error (`sys.stderr`) containing timestamps, severity (INFO, WARNING, CRITICAL), and outcome reasons.

---

## 5. MCP Server Design
The local MCP Server (`app/mcp_server.py`) exposes three domain-specific diagnostic tools to the agents:
- **`read_system_logs(service)`:** Retrieves simulated system logs (e.g., connection timeouts, access failures) for the targeted service.
- **`get_service_status(service)`:** Returns CPU utilization, memory footprints, and service states.
- **`restart_service(service, environment)`:** Simulates restarting services. If called with the `production` environment, it flags that authorization is required.

These tools are wired into `analyzer_agent` and `remediation_agent` using `McpToolset` to grant the agents real-time system visibility.

---

## 6. Human-in-the-Loop (HITL) Flow
To protect production integrity, OpsGuard includes an approval gate inside the workflow:
- **Triage Assessment:** If the `remediation_agent` indicates that a suggested fix requires production access (or if the user explicitly specifies the "production" environment), the `human_approval_check` node is triggered.
- **Pause & Resume:** The workflow suspends execution and yields an `adk_request_input` Event asking:
  > `⚠️ PRODUCTION SYSTEM ACCESS DETECTED. Do you approve executing this remediation? (type 'yes' to proceed, or 'no' to abort)`
- **Execution Guard:** The command is only executed inside the `execute_remediation` node if the user enters `yes`. Any other response aborts the recovery and returns a cancellation report.

---

## 7. Demo Walkthrough
The application was verified locally using the ADK Playground across three scenarios:
1. **Incident with Production Check (HITL):** A request to fix Nginx on production successfully queried logs via MCP, generated a restart suggestion, paused for manual approval, and successfully completed the restart after typing `yes`.
2. **Auto-Approved Change (Non-Prod):** A request to inspect Redis on development was auto-approved and resolved immediately since it did not affect production systems.
3. **Malicious Command Triage:** A prompt injection attack was successfully blocked at the security checkpoint, returning a `⛔ Access Denied` warning.

---

## 8. Impact / Value Statement
OpsGuard brings immediate benefits to engineering organizations:
- **Reduces MTTR:** Triage automation resolves service issues in seconds rather than minutes.
- **Minimizes Human Error:** Standardizes recovery steps, reducing typos and server misconfigurations.
- **Protects Production:** The human-in-the-loop gate ensures that automated systems do not make destructive modifications to live environments.
- **Enforces Compliance:** Structured JSON logs log every user prompt, redaction event, and user approval, providing a complete compliance history.
