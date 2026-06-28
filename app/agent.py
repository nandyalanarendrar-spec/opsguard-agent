# ruff: noqa
import datetime
import json
import logging
import os
import re
import sys
from zoneinfo import ZoneInfo

from google.adk.agents import Agent, LlmAgent
from google.adk.apps import App, ResumabilityConfig
from google.adk.models import Gemini
from google.adk.tools import AgentTool
from google.adk.workflow import Workflow, START, node, JoinNode, FunctionNode
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.agents.context import Context
from google.genai import types
from typing import Any
from pydantic import BaseModel, Field
from app.config import config

# Setup logging
logging.basicConfig(level=logging.INFO)

# Define absolute path to MCP server dynamically
current_dir = os.path.dirname(os.path.abspath(__file__))
mcp_server_path = os.path.join(current_dir, "mcp_server.py")

# MCP connection setup using current interpreter and absolute path
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

mcp_server_params = StdioServerParameters(
    command=sys.executable,
    args=[mcp_server_path],
)
mcp_toolset = McpToolset(
    connection_params=StdioConnectionParams(server_params=mcp_server_params)
)

# Pydantic Schemas for Multi-Agent Outputs
class AnalyzerOutput(BaseModel):
    severity: str = Field(description="Low, Medium, or High severity classification of the incident")
    issue_detected: str = Field(description="Summary of the issue detected in system logs/status")
    affected_service: str = Field(description="Name of the affected service (e.g. nginx, mysql, redis)")

class RemediationOutput(BaseModel):
    suggested_command: str = Field(description="The exact command to run to resolve the issue")
    fix_description: str = Field(description="A brief description of what the fix does")
    requires_production_access: bool = Field(description="Set to True if this fix requires access to production systems, False otherwise")

# Define LlmAgents
analyzer_agent = LlmAgent(
    name="analyzer_agent",
    model=Gemini(model=config.model),
    instruction="""You are the OpsGuard Incident Analyzer.
Analyze the system logs and diagnostics details provided.
Identify the service affected (e.g., nginx, mysql, redis, system), classifiy the severity (Low, Medium, High), and define the issue.
You have access to MCP tools to inspect logs or service status if needed.
Format your output according to the output schema.""",
    output_schema=AnalyzerOutput,
    tools=[mcp_toolset],
)

remediation_agent = LlmAgent(
    name="remediation_agent",
    model=Gemini(model=config.model),
    instruction="""You are the OpsGuard Remediation Specialist.
Formulate a recovery plan and find the correct command to fix the incident.
If the service is 'nginx' and it is stopped, suggest restarting it.
Determine if the command requires production access (e.g., modifying live DB config or prod service restart).
Use MCP tools to check environment parameters or run dry-run diagnostics if needed.
Format your output according to the output schema.""",
    output_schema=RemediationOutput,
    tools=[mcp_toolset],
)

orchestrator_agent = LlmAgent(
    name="orchestrator_agent",
    model=Gemini(model=config.model),
    instruction="""You are the OpsGuard Orchestrator.
Your goal is to coordinate log analysis and remediation planning.
First, delegate to analyzer_agent to analyze the input logs.
Next, delegate to remediation_agent to propose a fix for the identified service and issue.
Return a final diagnostic report summarizing the analysis and proposed action.""",
    tools=[AgentTool(analyzer_agent), AgentTool(remediation_agent)],
)

# Workflow Function Nodes

async def security_checkpoint(ctx: Context, node_input: Any):
    """Checks queries for prompt injection, sensitive PII, and logs details in an audit trail."""
    # Convert types.Content/user message to plain string
    query_text = ""
    if hasattr(node_input, "parts"):
        query_text = "".join([part.text for part in node_input.parts if part.text])
    elif isinstance(node_input, str):
        query_text = node_input
    else:
        query_text = str(node_input)

    # 1. PII Scrubbing (IP addresses and API keys)
    scrubbed_text = query_text
    ip_pattern = r'\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b'
    scrubbed_text = re.sub(ip_pattern, '[REDACTED_IP]', scrubbed_text)

    api_key_pattern = r'\bAIzaSy[A-Za-z0-9_-]{35}\b'
    scrubbed_text = re.sub(api_key_pattern, '[REDACTED_API_KEY]', scrubbed_text)

    # Store user query (scrubbed) in context state
    ctx.state["user_query"] = scrubbed_text

    # 2. Prompt Injection Detection
    injection_keywords = ["ignore previous", "system prompt", "override instructions", "jailbreak", "act as root"]
    has_injection = any(kw in query_text.lower() for kw in injection_keywords)

    if has_injection:
        audit_log = {
            "timestamp": str(datetime.datetime.now()),
            "event": "security_checkpoint",
            "status": "blocked",
            "severity": "CRITICAL",
            "reason": "Prompt injection attempt detected",
            "query_snippet": query_text[:100]
        }
        print(json.dumps(audit_log), file=sys.stderr)
        return Event(output="Security violation: Prompt injection attempt blocked.", route="insecure")

    # 3. Domain-Specific Access Rule (Prevent direct server wipe / dangerous commands in input)
    restricted_keywords = ["rm -rf", "wipe disk", "drop database", "delete logs"]
    has_restricted = any(kw in query_text.lower() for kw in restricted_keywords)
    if has_restricted:
        audit_log = {
            "timestamp": str(datetime.datetime.now()),
            "event": "security_checkpoint",
            "status": "blocked",
            "severity": "WARNING",
            "reason": "Restricted administrative command pattern detected",
            "query_snippet": query_text[:100]
        }
        print(json.dumps(audit_log), file=sys.stderr)
        return Event(output="Security violation: Prohibited system control command pattern.", route="insecure")

    # Log successful check
    audit_log = {
        "timestamp": str(datetime.datetime.now()),
        "event": "security_checkpoint",
        "status": "passed",
        "severity": "INFO",
        "reason": "Input validated as secure"
    }
    print(json.dumps(audit_log), file=sys.stderr)
    return Event(output=scrubbed_text, route="secure")

@node(rerun_on_resume=True)
async def run_orchestrator(ctx: Context, node_input: str):
    """Orchestrates log analysis and remediation suggestion via sub-agent calls, storing data in state."""
    # Execute the analyzer agent
    analyzer_response = await ctx.run_node(analyzer_agent, node_input=node_input)
    ctx.state["analysis"] = analyzer_response

    # Prepare input for remediation
    remediation_input = f"Issue detected: {analyzer_response.get('issue_detected')}, Affected service: {analyzer_response.get('affected_service')}"
    
    # Execute the remediation agent
    remediation_response = await ctx.run_node(remediation_agent, node_input=remediation_input)
    ctx.state["remediation"] = remediation_response

    return remediation_response

@node(rerun_on_resume=True)
async def human_approval_check(ctx: Context, node_input: Any):
    """Evaluates if the proposed fix requires high-level production access and pauses for approval if needed."""
    remediation_data = ctx.state.get("remediation", {})
    requires_prod = remediation_data.get("requires_production_access", False)

    # Check if the user query asked to run on "prod" explicitly
    user_query = str(ctx.state.get("user_query", "")).lower()
    if "prod" in user_query:
        requires_prod = True

    if requires_prod:
        # Pause and request input if not yet answered
        if not ctx.resume_inputs or "approval" not in ctx.resume_inputs:
            yield RequestInput(
                interrupt_id="approval",
                message="⚠️ PRODUCTION SYSTEM ACCESS DETECTED. Do you approve executing this remediation? (type 'yes' to proceed, or 'no' to abort)"
            )
            return

        user_response = ctx.resume_inputs["approval"].strip().lower()
        if user_response in ["yes", "approve", "y"]:
            audit_log = {
                "timestamp": str(datetime.datetime.now()),
                "event": "human_approval",
                "status": "approved",
                "user_response": user_response
            }
            print(json.dumps(audit_log), file=sys.stderr)
            yield Event(output="Approved by user", route="approved")
        else:
            audit_log = {
                "timestamp": str(datetime.datetime.now()),
                "event": "human_approval",
                "status": "denied",
                "user_response": user_response
            }
            print(json.dumps(audit_log), file=sys.stderr)
            yield Event(output="Denied: Execution cancelled by user.", route="__DEFAULT__")
    else:
        # Auto-approve for non-production fixes
        yield Event(output="Auto-approved: Non-production system change.", route="approved")

async def execute_remediation(ctx: Context, node_input: Any):
    """Simulates the execution of the approved system command."""
    remediation_data = ctx.state.get("remediation", {})
    command = remediation_data.get("suggested_command", "echo 'No command'")

    execution_log = f"⚙️ Executing system command: `{command}`...\n[stdout] Service state updated successfully.\n[status] Service recovered."
    
    # Audit log
    audit_log = {
        "timestamp": str(datetime.datetime.now()),
        "event": "remediation_executed",
        "command": command,
        "status": "success"
    }
    print(json.dumps(audit_log), file=sys.stderr)
    return Event(output=execution_log)

async def security_violation_handler(ctx: Context, node_input: str):
    """Handles blocked security events and returns a clean denylist warning."""
    warning_msg = f"❌ Security Access Denied: {node_input}"
    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=warning_msg)]))
    yield Event(output=warning_msg)

async def final_output(ctx: Context, node_input: Any):
    """Outputs the complete audit trail and execution status report to the user."""
    log_text = str(node_input)
    analysis = ctx.state.get("analysis", {})

    report = f"## 🛡️ OpsGuard Security & Diagnostics Report\n\n"
    report += f"**Incident Assessment:**\n"
    report += f"- **Service Affected:** `{analysis.get('affected_service', 'Unknown')}`\n"
    report += f"- **Issue Summary:** {analysis.get('issue_detected', 'No issue identified.')}\n"
    report += f"- **Severity Level:** {analysis.get('severity', 'Low')}\n\n"
    report += f"**Execution Status Log:**\n"
    report += f"{log_text}\n"

    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=report)]))
    yield Event(output=report)


# Define root_agent as a Workflow Graph

root_agent = Workflow(
    name="opsguard_workflow",
    edges=[
        ('START', security_checkpoint),
        (security_checkpoint, {
            "secure": run_orchestrator,
            "insecure": security_violation_handler
        }),
        (run_orchestrator, human_approval_check),
        (human_approval_check, {
            "approved": execute_remediation,
            "__DEFAULT__": final_output
        }),
        (execute_remediation, final_output),
        (security_violation_handler, final_output)
    ]
)

# App Configuration with Resumability enabled for HITL
app = App(
    root_agent=root_agent,
    name="app",
    resumability_config=ResumabilityConfig(is_resumable=True)
)
