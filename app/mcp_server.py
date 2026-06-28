import sys
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("opsguard-mcp")

@mcp.tool()
def read_system_logs(service: str) -> str:
    """Reads simulated system logs for a given service.
    
    Args:
        service: Name of the service (e.g. nginx, mysql, redis)
    """
    service_lower = service.lower()
    if "nginx" in service_lower:
        return "[2026-06-28 22:45:10] [error] 1432#0: *87312 connect() failed (111: Connection refused) while connecting to upstream, client: 192.168.1.15"
    elif "mysql" in service_lower:
        return "[2026-06-28 22:46:15] [Warning] [MY-010926] [Server] Access denied for user 'root'@'localhost' (using password: NO)"
    elif "redis" in service_lower:
        return "[128] 28 Jun 22:47:00.123 # Server started. OOM command blocked."
    return f"No logs found for service: {service}"

@mcp.tool()
def get_service_status(service: str) -> str:
    """Gets the operational status and metrics (CPU/Memory) for a service.
    
    Args:
        service: Name of the service (nginx, mysql, redis)
    """
    service_lower = service.lower()
    if "nginx" in service_lower:
        return "Service: nginx\nStatus: inactive (dead)\nCPU: 0.0%\nMemory: 0MB\nUptime: 0s"
    elif "mysql" in service_lower:
        return "Service: mysql\nStatus: active (running)\nCPU: 1.2%\nMemory: 256MB\nUptime: 45h"
    elif "redis" in service_lower:
        return "Service: redis\nStatus: active (running)\nCPU: 0.5%\nMemory: 12MB\nUptime: 102h"
    return f"Service {service} is unknown."

@mcp.tool()
def restart_service(service: str, environment: str) -> str:
    """Restarts a system service in a specific environment.
    
    Args:
        service: Name of the service (nginx, mysql, redis)
        environment: Target environment (production, staging, development)
    """
    if environment.lower() == "production":
        return f"Warning: Service restart for '{service}' on production requires human user approval."
    return f"Success: Service '{service}' restarted on {environment}."

if __name__ == "__main__":
    mcp.run()
