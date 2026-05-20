================================================================================
        AI AGENTS + TOOL CALLING + ORCHESTRATION — COMPLETE WORKFLOW
        Example: Gmail Read + Google Drive Fetch + Gmail Send + Slack Post
================================================================================


USER PROMPT
-----------
  "Read my email from Gmail and get machie_learning.pdf from Google Drive
   and send it to Gmail and also send it to Slack #web channel"

................................................................................


LAYER 1 — ENTRY POINT
================================================================================

  FILE : chat_interface.js
  ........................

  receiveUserMessage(rawText)
      |
      |-- Captures raw string from chat input
      |-- Validates it is not empty
      |
      v
  initOrchestrationSession(msg)
      |
      |-- Creates a unique session_id for this pipeline run
      |-- Timestamps the request
      |-- Passes msg to Orchestrator
      |
      v
  [Hands off to LAYER 2]


................................................................................


LAYER 2 — INTENT PARSING
================================================================================

  FILE : intent_parser.js
  .......................

  parseIntent(prompt)
      |
      |-- Sends the raw prompt to LLM (claude-sonnet-4-20250514)
      |-- System prompt tells LLM: "Extract every distinct user action as JSON"
      |-- LLM reads keywords:
      |       "Read my email"       --> action: READ_EMAIL
      |       "get the pdf file"    --> action: FETCH_FILE
      |       "send it to gmail"    --> action: SEND_EMAIL
      |       "send it to slack"    --> action: POST_TO_CHANNEL
      |
      v
  extractSubTasks(intentList)
      |
      |-- Converts raw intents to concrete task objects:
      |
      |     TASK_1 = { id:"t1", action:"READ_EMAIL",     service:"gmail"  }
      |     TASK_2 = { id:"t2", action:"FETCH_FILE",     service:"gdrive",
      |                         filename:"machie_learning.pdf"             }
      |     TASK_3 = { id:"t3", action:"SEND_EMAIL",     service:"gmail"  }
      |     TASK_4 = { id:"t4", action:"POST_TO_CHANNEL",service:"slack",
      |                         channel:"#web"                             }
      |
      v
  identifyEntities(prompt)
      |
      |-- Pulls named entities from the prompt:
      |       service names  : Gmail, Google Drive, Slack
      |       filename       : machie_learning.pdf
      |       channel name   : #web
      |
      v
  [Passes 4 task objects to LAYER 3]


................................................................................


LAYER 3 — TASK PLANNING + DEPENDENCY GRAPH
================================================================================

  FILE : task_planner.js
  ......................

  buildTaskGraph(subTasks)
      |
      |-- Creates a Directed Acyclic Graph (DAG)
      |-- Each task = node, each dependency = directed edge
      |
      |     [TASK_1]          [TASK_2]
      |        |                 |
      |        |          (blocks until done)
      |        |               / \
      |        |         [TASK_3] [TASK_4]
      |
      v

  FILE : dependency_resolver.js
  .............................

  resolveDependencies(graph)
      |
      |-- Scans each task for inputs it needs from other tasks
      |
      |     TASK_1 --> no dependencies         --> status: READY
      |     TASK_2 --> no dependencies         --> status: READY
      |     TASK_3 --> needs TASK_2 output     --> status: BLOCKED
      |     TASK_4 --> needs TASK_2 output     --> status: BLOCKED
      |
      v
  identifyParallelTasks(graph)
      |
      |-- Groups tasks by execution wave:
      |
      |     WAVE 1 (parallel) : TASK_1 + TASK_2   (both READY)
      |     WAVE 2 (parallel) : TASK_3 + TASK_4   (unblocked after TASK_2)
      |
      v
  prioritizeTasks(graph)
      |
      |-- Assigns priority score to each task
      |-- TASK_2 gets highest priority (it blocks 2 other tasks)
      |
      v
  [Passes execution plan to LAYER 4]


................................................................................


LAYER 4 — TOOL REGISTRY LOOKUP
================================================================================
  HOW THE SYSTEM DECIDES WHICH TOOL TO USE FOR EACH TASK
--------------------------------------------------------------------------------

  FILE : tool_registry.js
  .......................

  lookupTool(taskType, targetService)
      |
      |-- Reads tool_manifest.json
      |-- Matches task action + service to registered tool entry
      |
      |     taskType="READ_EMAIL"      + service="gmail"  --> gmail_read_tool
      |     taskType="FETCH_FILE"      + service="gdrive" --> drive_fetch_tool
      |     taskType="SEND_EMAIL"      + service="gmail"  --> gmail_send_tool
      |     taskType="POST_TO_CHANNEL" + service="slack"  --> slack_post_tool
      |
      v

  FILE : tool_manifest.json
  .........................

  scoreToolMatch(task, toolList)
      |
      |-- If multiple tools match, scores each by:
      |       keyword overlap score  (how many task keywords match tool tags)
      |       service specificity    (exact service name match > partial match)
      |       historical success     (has this tool worked before for this user)
      |-- Picks highest-scoring tool
      |
      v
  validateToolAccess(toolId, sessionCredentials)
      |
      |-- Checks OAuth token exists for that service
      |-- Checks token is not expired
      |-- If expired --> triggers token refresh flow
      |-- If missing --> returns AUTH_ERROR to orchestrator
      |
      v
  buildToolCallSpec(tool, taskParams)
      |
      |-- Assembles final call object:
      |       tool_id, function_name, parameters, auth_header, timeout_ms
      |
      v
  [Returns 4 ToolCallSpec objects to LAYER 5]


................................................................................


LAYER 5 — AGENT SPAWNING
================================================================================
  ONE AGENT IS CREATED PER TASK
--------------------------------------------------------------------------------

  FILE : agent_manager.js
  .......................

  spawnAgent(agentType, taskSpec)
      |
      |-- Creates 4 isolated agent instances:
      |
      |     AGENT_1 --> type: GmailReaderAgent  file: gmail_agent.js
      |     AGENT_2 --> type: DriveFetchAgent   file: drive_agent.js
      |     AGENT_3 --> type: GmailSendAgent    file: gmail_agent.js
      |     AGENT_4 --> type: SlackPostAgent    file: slack_agent.js
      |
      |-- Each agent is isolated — they do NOT share memory
      |-- Each agent only knows its own task and its own tool
      |
      v
  assignCredentials(agent, oauthTokens)
      |
      |-- Injects only the credentials that agent needs:
      |
      |     AGENT_1 --> Gmail OAuth token
      |     AGENT_2 --> Google Drive OAuth token
      |     AGENT_3 --> Gmail OAuth token
      |     AGENT_4 --> Slack Bot token
      |
      v
  registerAgent(agentId, orchestratorRef)
      |
      |-- Registers each agent in the active agent table
      |-- Each agent gets a callback pointer back to the orchestrator
      |   so it can report results when done
      |
      v
  [All 4 agents now alive. Orchestrator triggers WAVE 1]


................................................................................


LAYER 6 — PARALLEL TOOL EXECUTION  (WAVE 1)
================================================================================
  TASK_1 and TASK_2 execute at the same time
--------------------------------------------------------------------------------


  ┌─────────────────────────────────┐   ┌─────────────────────────────────┐
  │  AGENT_1 — GmailReaderAgent     │   │  AGENT_2 — DriveFetchAgent      │
  │  FILE: gmail_agent.js           │   │  FILE: drive_agent.js           │
  │.................................│   │.................................│
  │                                 │   │                                 │
  │  authenticateGmail(oauthToken)  │   │  authenticateDrive(oauthToken)  │
  │    |                            │   │    |                            │
  │    v                            │   │    v                            │
  │  fetchInboxMessages(filters)    │   │  searchFileByName(filename)     │
  │    |                            │   │    |                            │
  │    | calls Gmail API            │   │    | calls Drive API            │
  │    | messages.list()            │   │    | files.list()               │
  │    | returns email list         │   │    | query: name=machie_...pdf  │
  │    |                            │   │    | returns: file_id           │
  │    v                            │   │    v                            │
  │  parseEmailContent(rawResponse) │   │  downloadFileById(fileId)       │
  │    |                            │   │    |                            │
  │    | extracts subject, body,    │   │    | calls Drive API            │
  │    | sender, date for each mail │   │    | files.get(alt=media)       │
  │    |                            │   │    | streams binary PDF bytes   │
  │    v                            │   │    v                            │
  │  returnEmailList(parsed)        │   │  returnFileBlob(fileId)         │
  │    |                            │   │    |                            │
  │    | posts result to store      │   │    | posts FileBlob to store    │
  │    | result[t1] = emailList     │   │    | result[t2] = pdfBlob       │
  │    | --> TASK_1 = DONE          │   │    | --> TASK_2 = DONE          │
  │                                 │   │                                 │
  └─────────────────────────────────┘   └─────────────────────────────────┘

  Both agents report DONE to orchestrator.
  Orchestrator sees TASK_2 = DONE --> unblocks TASK_3 and TASK_4
  WAVE 2 begins.


................................................................................


LAYER 6 — PARALLEL TOOL EXECUTION  (WAVE 2)
================================================================================
  TASK_3 and TASK_4 execute at the same time, both using the PDF from TASK_2
--------------------------------------------------------------------------------


  ┌─────────────────────────────────┐   ┌─────────────────────────────────┐
  │  AGENT_3 — GmailSendAgent       │   │  AGENT_4 — SlackPostAgent       │
  │  FILE: gmail_agent.js           │   │  FILE: slack_agent.js           │
  │.................................│   │.................................│
  │                                 │   │                                 │
  │  authenticateGmail(oauthToken)  │   │  authenticateSlack(botToken)    │
  │    |                            │   │    |                            │
  │    v                            │   │    v                            │
  │  fetchFileBlob(task_id="t2")    │   │  fetchFileBlob(task_id="t2")    │
  │    |                            │   │    |                            │
  │    | reads PDF from result      │   │    | reads PDF from result      │
  │    | store (shared read-only)   │   │    | store (shared read-only)   │
  │    |                            │   │    |                            │
  │    v                            │   │    v                            │
  │  composeEmail(                  │   │  resolveChannelId(              │
  │    to, subject, body,           │   │    workspaceName, "#web")       │
  │    attachment=pdfBlob)          │   │    |                            │
  │    |                            │   │    | calls Slack API            │
  │    | builds MIME payload        │   │    | conversations.list()       │
  │    | attaches PDF as base64     │   │    | maps "#web" to channel_id  │
  │    |                            │   │    |                            │
  │    v                            │   │    v                            │
  │  sendEmailViaGmailAPI(payload)  │   │  uploadFileToSlack(             │
  │    |                            │   │    channelId, pdfBlob)          │
  │    | calls Gmail API            │   │    |                            │
  │    | messages.send()            │   │    | calls Slack API            │
  │    | status 200 = delivered     │   │    | files.upload()             │
  │    |                            │   │    | PDF appears in #web        │
  │    v                            │   │    v                            │
  │  reportResult(t3, success)      │   │  postMessageToChannel(          │
  │    |                            │   │    channelId, text)             │
  │    | result[t3] = SENT_OK       │   │    |                            │
  │    | --> TASK_3 = DONE          │   │    | sends companion message    │
  │                                 │   │    v                            │
  └─────────────────────────────────┘   │  reportResult(t4, success)      │
                                        │    |                            │
                                        │    | result[t4] = POSTED_OK     │
                                        │    | --> TASK_4 = DONE          │
                                        │                                 │
                                        └─────────────────────────────────┘


................................................................................


LAYER 7 — RESULT AGGREGATION
================================================================================

  FILE : result_aggregator.js
  ...........................

  pollCompletionStatus(taskGraph)
      |
      |-- Runs on a tick (every 200ms)
      |-- Checks status of all 4 tasks
      |-- Waits until all = DONE
      |
      v
  collectAgentResult(agentId, result)
      |
      |-- Called by each agent when it finishes
      |-- Stores output keyed by task_id:
      |
      |     results["t1"] = [ list of email objects         ]
      |     results["t2"] = [ pdfBlob, filename, size       ]
      |     results["t3"] = [ sent_status, recipient, ts    ]
      |     results["t4"] = [ slack_ts, channel_id, status  ]
      |
      v
  mergeOutputs(results)
      |
      |-- Combines all 4 result objects into one summary object
      |
      v
  handleAgentError(agentId, error)
      |
      |-- If any task failed:
      |       retryable error  --> re-queues the task (max 3 retries)
      |       auth error       --> returns AUTH_REQUIRED to user
      |       fatal error      --> marks task FAILED, continues rest
      |
      v
  [Passes merged summary to LAYER 8]


................................................................................


LAYER 8 — FINAL RESPONSE
================================================================================

  FILE : response_builder.js
  ..........................

  buildFinalResponse(mergedOutput)
      |
      |-- Formats merged output into readable summary:
      |
      |     "Done! Here is what I completed:
      |      - Read 5 emails from your Gmail inbox
      |      - Retrieved machie_learning.pdf (2.4 MB) from Google Drive
      |      - Sent machie_learning.pdf via Gmail to [recipient]
      |      - Shared machie_learning.pdf in Slack #web channel"
      |
      v
  streamResponseToChat(response)
      |
      |-- Streams reply token-by-token to chat_interface.js
      |-- User sees response appear word by word
      |
      v
  closeOrchestrationSession(session_id)
      |
      |-- Releases agent contexts from memory
      |-- Closes open OAuth connections
      |-- Logs full session trace to audit log
      |
      v
  [USER SEES FINAL CONFIRMATION]


................................................................................


FULL FILE MAP
================================================================================

  chat_interface.js         Entry point. Receives user message, streams reply.
  main_orchestrator.js      Central brain. Owns the full pipeline.
  intent_parser.js          Converts raw prompt into structured task list.
  task_planner.js           Builds execution graph from task list.
  dependency_resolver.js    Finds which tasks block which other tasks.
  tool_registry.js          Looks up the right tool for each task + validates auth.
  tool_manifest.json        Static catalogue of all registered tools.
  agent_manager.js          Creates, configures, and registers sub-agents.
  base_agent.js             Shared base class all agents inherit from.
  gmail_agent.js            Handles all Gmail operations (read + send).
  drive_agent.js            Handles all Google Drive operations (search + download).
  slack_agent.js            Handles all Slack operations (resolve channel + upload).
  result_aggregator.js      Collects and merges outputs from all agents.
  response_builder.js       Formats final answer and streams it to user.


................................................................................


DECISION LOGIC SUMMARY
================================================================================
  HOW THE SYSTEM KNOWS WHAT TO DO AT EACH STEP
--------------------------------------------------------------------------------

  Q: How does it know WHAT the user wants?
  A: intent_parser.js sends the prompt to an LLM. The LLM extracts
     action verbs ("read", "get", "send", "post") and maps them to
     typed task objects. This is parseIntent() + extractSubTasks().

  Q: How does it pick the RIGHT tool for a task?
  A: tool_registry.js does a two-key lookup: (action_type + service_name).
     This hits tool_manifest.json which is a pre-registered catalogue.
     lookupTool("READ_EMAIL", "gmail") always returns gmail_read_tool.
     If multiple tools match, scoreToolMatch() picks highest scorer.

  Q: How does it know which tasks to run first?
  A: dependency_resolver.js builds a graph. If Task B needs Task A's
     output, Task B is BLOCKED until Task A is DONE. Tasks with no
     dependencies are READY immediately and run in parallel (WAVE 1).

  Q: How does Task 3 get the PDF that Task 2 downloaded?
  A: result_aggregator.js maintains a shared read-only result store.
     After TASK_2 finishes, result["t2"] = pdfBlob. TASK_3 and TASK_4
     agents both call fetchFileBlob("t2") to read from that store.
     They never call each other directly — the orchestrator is the
     only data bus.

  Q: How does it actually execute the tool (make the real API call)?
  A: Each agent file (gmail_agent.js, drive_agent.js, slack_agent.js)
     imports the official SDK for its service. When the orchestrator
     gives the agent a GO signal, the agent calls its own function
     (e.g. fetchInboxMessages()) which makes a real authenticated
     HTTP request to the external API. The agent is the last mile.

  Q: What happens if one tool fails?
  A: handleAgentError() in result_aggregator.js intercepts it.
     If it is a network error it retries up to 3 times. If it is an
     auth error the whole pipeline pauses and asks the user to
     reconnect their account. If it is a fatal error that task is
     marked FAILED but the other tasks continue.


================================================================================
  END OF WORKFLOW DOCUMENT
================================================================================