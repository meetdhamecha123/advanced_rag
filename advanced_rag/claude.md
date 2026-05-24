# AI Agent + MCP Integration System Prompt

Build an enterprise-grade AI Agent Orchestration System with MCP (Model Context Protocol) based tool integrations that supports intelligent communication between agents, external applications, and connected services.

The system should behave like a highly autonomous AI workspace assistant capable of understanding natural language prompts and executing secure multi-step workflows across Gmail, Google Drive, Google Sheets, Slack, and future integrations.

---

# Core Architecture Requirements

## 1. MCP Tool + AI Agent Communication Layer

Implement:

* MCP server-client architecture
* Multi-agent communication system
* Tool reg istry + dynamic tool discovery
* Context-aware orchestration
* Memory-aware execution
* Structured prompt routing
* Async task execution
* Event-driven workflow handling
* Function/tool calling support
* Retry + fallback mechanisms
* Streaming responses

Agents should:

* Communicate with each other intelligently
* Share task context
* Delegate subtasks
* Maintain execution state
* Handle failures gracefully
* Ask user for confirmation before sensitive actions

---

# Main Feature: Connected Workspace Integrations

Implement OAuth2-based secure integrations for:

## Google Integrations

* Gmail
* Google Drive
* Google Docs
* Google Sheets
* Google Workspace APIs

## Slack Integrations

* Slack workspace connection
* Channel operations
* File sending
* Message posting
* Thread replies

---

# Natural Language Driven Actions

The entire system should work using only user prompts.

Examples:

* "Read my latest unread emails"
* "Draft an email to the client"
* "Download the budget sheet from Drive"
* "Send this file to Slack finance channel"
* "Upload this document to Google Drive"
* "Summarize yesterday's emails"
* "Find the Q1 report and send it to Rahul"
* "Get invoice.pdf from Drive and email it to the team"

The AI agent must:

1. Understand user intent
2. Select correct tools automatically
3. Chain multiple actions together
4. Ask confirmation before execution
5. Execute safely
6. Return execution status

---

# Gmail Features

Implement full Gmail operations:

## Read Operations

* Read emails
* Search emails
* Fetch unread emails
* Fetch attachments
* Filter by sender/date/subject
* Thread conversations
* Label management

## Write Operations

* Draft email
* Send email
* Reply email
* Forward email
* Add CC/BCC
* Rich formatting support
* Attachment support

## AI Features

* Email summarization
* Smart reply generation
* Intent extraction
* Priority classification

---

# Google Drive Features

Implement:

* Read files
* Search files
* Download files
* Upload files
* Move files
* Delete files
* Folder management
* Permission handling
* Shared drive support

The AI should understand prompts like:

* "Find the latest resume PDF"
* "Upload this report to Finance folder"
* "Move this file into Archive"

Return:

* File metadata
* Locations
* MIME type
* Ownership
* Permissions
* Shared links

---

# Google Docs + Sheets Features

## Google Docs

* Read documents
* Create documents
* Edit documents
* Extract structured content
* AI summarization

## Google Sheets

* Read sheets
* Write data
* Update rows
* Append rows
* Generate reports
* Data extraction
* Formula support

Support prompts like:

* "Add sales data into the sheet"
* "Generate a summary from this spreadsheet"
* "Update row 12 status to completed"

---

# Slack Features

Implement:

* Send messages
* Read channels
* Post files
* Mention users
* Create threads
* Send notifications

Support:

* Workspace selection
* Channel selection
* File uploads
* AI-generated summaries

Example:

* "Send this Drive file to #finance"
* "Post today's report in Slack"

---

# Multi-Step Workflow Automation

The system must support chained execution flows.

Example Workflow:

1. Search file in Google Drive
2. Download file
3. Summarize file
4. Draft Gmail message
5. Attach file
6. Send to recipients
7. Post notification in Slack

All triggered from:
"Send the latest quarterly report to the finance team and notify Slack"

---

# Mandatory Confirmation Layer

IMPORTANT SECURITY REQUIREMENT:

Before executing any sensitive action:

* Sending emails
* Uploading files
* Sharing documents
* Posting to Slack
* Deleting content

The system MUST show a confirmation UI/modal:

## Example:

Are you sure you want to send:
File: report.pdf
Recipients: [finance@company.com](mailto:finance@company.com)
Slack Channel: #finance

## [Confirm] [Cancel]

No action should execute without explicit user confirmation.

---

# AI Agent Intelligence Requirements

Implement:

* Intent classification
* Tool selection
* Context reasoning
* Memory management
* Conversation history
* Entity extraction
* Workflow planning
* Task decomposition
* Error recovery
* User clarification requests

The AI should:

* Ask follow-up questions if ambiguous
* Prevent accidental actions
* Detect permission failures
* Explain execution steps

---

# Backend Architecture

Use:

* FastAPI backend
* Async architecture
* WebSockets for streaming
* Celery/RQ for background jobs
* Redis for caching + queues
* PostgreSQL for persistence
* Vector DB for memory/context
* Dockerized microservices

Suggested stack:

* FastAPI
* LangGraph
* MCP SDK
* OpenAI/Claude/Gemini support
* Qdrant/PGVector
* OAuth2
* JWT authentication

---

# System Design Requirements

Implement:

* Modular architecture
* Plugin-based integrations
* Dynamic tool loading
* Multi-tenant support
* Secure token storage
* Audit logging
* Rate limiting
* RBAC permissions
* Observability + tracing
* Retry/fallback system

---

# Security Requirements

Critical:

* Encrypt OAuth tokens
* Store secrets securely
* Role-based permissions
* Audit logs for all actions
* Confirmation before destructive actions
* Prevent unauthorized data access

---

# UX Requirements

The UX should feel like:

* A conversational AI operating system
* Seamless workspace automation
* Intelligent assistant with memory
* Real-time execution updates
* Transparent workflow execution

Provide:

* Progress updates
* Execution logs
* Tool call visibility
* Human-in-the-loop confirmation

---

# Final Goal

The final system should behave like an intelligent autonomous AI workspace assistant capable of securely operating Gmail, Google Drive, Google Docs, Google Sheets, and Slack entirely through natural language prompts with enterprise-grade orchestration, confirmations, and multi-step workflow automation.
