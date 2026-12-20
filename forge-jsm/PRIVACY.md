# Vendor Status for JSM — privacy

Last updated: 10 December 2026.

**What the app reads.** The summary, description and creation time of the Jira Service Management request it is opened on (scope `read:jira-work`). It reads them inside your Atlassian site to find which vendor the request names and when it was raised.

**What leaves your site.** Nothing from your requests. The app downloads public incident data from github.com/VovikP/atlassian-status (raw.githubusercontent.com) and from the vendors' public status feeds (for example www.githubstatus.com). These requests carry no ticket text, no user names and no site identifiers beyond what Atlassian's platform sends for any outbound request.

**What it stores.** Only that public incident data, cached in the app's Forge storage on Atlassian's infrastructure. It stores no personal data, no request content and no user information.

**Who processes data.** The app runs on Atlassian Forge. The developer has no access to your site's data.

**Contact.** Open an issue at https://github.com/VovikP/atlassian-status/issues
