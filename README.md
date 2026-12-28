# D365 Sales Hub for Perplexity Computer

A skill for sellers, sales managers and Dynamics 365 administrators.

## What it does

- Reviews pipeline and flags overdue, inactive or incomplete deals
- Compares two pipeline snapshots to show what is new, slipped, resized, won, lost or missing
- Audits data quality: possible duplicates, missing fields, disabled owners and deals without activity
- Checks quotes and orders: expired quotes, won deals without an order and amounts that do not match
- Prepares account, lead and deal briefs
- Checks lead lists for duplicates before import
- Qualifies leads and closes opportunities, with your approval first
- Guides Sales Hub configuration and live-data setup

It works with an exported Sales Hub view. Reading or updating live records needs a Dynamics 365 or Dataverse connection, which your administrator sets up.

If your orders are kept in Dynamics 365 Finance and Operations, say so when you ask for quote and order checks. Orders that are not synced or linked to a deal can look missing in Sales. Attach an export of the Sales order headers V2 data entity as well, and the skill checks both systems.

## Install in Perplexity

You need a Perplexity plan that includes Computer. In an organization, your administrator must allow personal plugins.

1. Open **Plugins** in the sidebar.
2. Select **Add custom > Import plugin from GitHub**.
3. Paste this address:

   ```
   https://github.com/RajibHasanTheDi/d365-sales-hub-plugin
   ```

4. Check that **d365-sales-hub** is listed on the plugin's page.

Then start a Computer task, attach a Sales Hub export and try one of the prompts below.

## Try

- "Review this Sales Hub export and tell me which deals need attention."
- "Compare these two pipeline exports and show me what slipped since last week."
- "Audit these account and contact exports for duplicates and missing fields."
- "Which won deals have no order, and which quotes have expired?"
- "Check these won deals and quotes against this Finance and Operations order export."
- "Brief me on Contoso before my 2 PM call."
- "Check this lead list for duplicates before I import it."
- "Close the Fabrikam opportunity as won for $240,000."
- "How should I set up lead qualification in Sales Hub?"

## Privacy

The package holds instructions and four local scripts. It contains no credentials and sends no data itself. Data you share or connect is handled by Perplexity and the services you connect.

This is an independent project. It is not affiliated with or endorsed by Microsoft or Perplexity. Microsoft and Dynamics 365 are trademarks of Microsoft.

## License

[MIT](LICENSE). Copyright (c) 2026 Rajib Mazhar Hasan.
