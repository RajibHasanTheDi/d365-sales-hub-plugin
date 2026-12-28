# Connect live Dynamics 365 data

An export is enough for reviews. Live access needs an administrator. Microsoft's pages list the clients they document; if Perplexity is not among them, say the setup is untested until a read succeeds. Check the linked pages before giving steps.

## Choose a server

| Server | Best for | URL |
|---|---|---|
| Dataverse | Reading and editing records | `https://{org-host}/api/mcp` |
| Dynamics 365 Sales | Sales actions and insights | `https://agent365.svc.cloud.microsoft/mcp/environments/{environment-id}/servers/{server-name}` |

Microsoft documents more than one Sales server name, including `mcp_D365CX_Sales` and `msdyn_SalesMCPServer`. Use the one in the current article for the user's setup. Each environment needs its own connection. Start with a sandbox.

## Administrator steps for Dataverse

1. In Microsoft Entra, register an app. Add the redirect address shown in Perplexity's custom connector instructions.
2. Under API permissions, add **Dynamics CRM > Delegated permissions > mcp.tools**. Grant consent if tenant policy requires it.
3. In the Power Platform admin center, open **Manage > Environments > {environment} > Settings > Product > Features**. Turn on **Allow MCP clients to interact with Dataverse MCP server**.
4. Open **Advanced Settings**. Under allowed clients, add the app's client ID and set **Is Enabled** to **Yes**.
5. Give the user the least-privileged security role that covers the task.

The Sales server needs different consent and permissions. Follow Microsoft's gateway article below.

## User steps in Perplexity

1. Open **Plugins > Add custom > Add MCP connector > Remote**.
2. Enter a name that includes the environment, and the server URL. Under **Advanced**, choose OAuth and enter the client details from the administrator there, not in chat.
3. Connect and sign in with a work account. An organization may block custom connectors; its Perplexity administrator controls that.
4. Test with one read, such as five open opportunities. Compare with the same view in Sales Hub.

## Warn before connecting

- Calls from outside Copilot Studio can use billable Copilot Credits, depending on licences.
- CRM data will leave Dynamics 365 for the connected service. The organization must approve that.

## Troubleshoot

| Symptom | Check |
|---|---|
| `AADSTS50011` | The redirect address does not match the app registration |
| Signed in, but refused | The client ID is not enabled in that environment, or consent is missing |
| Sales server returns 404 `RouteNotFound` | `/mcp/environments/` is missing from the URL |
| Connected, but rows are missing | Security role, wrong environment, or a filter |

## References

- https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-other-clients
- https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-disable
- https://learn.microsoft.com/en-us/dynamics365/sales/developer/connect-sales-mcp-server-agent365-tooling-gateway
- https://www.perplexity.ai/help-center/en/articles/13915507-adding-custom-remote-connectors
