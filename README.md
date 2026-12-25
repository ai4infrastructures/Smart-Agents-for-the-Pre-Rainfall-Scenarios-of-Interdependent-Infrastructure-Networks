## KGP-EFA agent demonstrations

### 1. Operation of the KGP-EFA agent prototype

This clip shows the **KGP and EFA modules** running in the prototype with **GPT-6.2 sol** for task R-06.

<p align="center">
  <img src="./Videos/Shown%20in%20README/kgp-efa.gif" width="100%" alt="KGP generates an execution plan and EFA runs the tools for the Shelby County case.">
</p>

[Full video of the KGP-EFA agent prototype (MP4, 3:02)](https://media.githubusercontent.com/media/ai4infrastructures/Smart-Agents-for-the-Pre-Rainfall-Scenarios-of-Interdependent-Infrastructure-Networks/main/Videos/Operation%20of%20the%20KGP-EFA%20agent%20prototype.mp4)

### 2. Updating the IIN-PRS tool kit

This clip shows how to update the **IIN-PRS tool kit** using the prototype.

<p align="center">
  <img src="./Videos/Shown%20in%20README/tool-kit-update.gif" width="100%" alt="The developer enters the tool description and the prototype confirms that the tool kit has been updated.">
</p>

[Full video of the tool kit update (MP4, 0:31)](https://raw.githubusercontent.com/ai4infrastructures/Smart-Agents-for-the-Pre-Rainfall-Scenarios-of-Interdependent-Infrastructure-Networks/main/Videos/Tool%20kit%20updating.mp4)

## Supplementary materials

[Supplementary material (Word)](./Supplementary%20material.docx)

### Code and videos

| Resource | Specific content | Corresponding parts in the manuscript |
| --- | --- | --- |
| [IIN-PRS tools](./Codes%20for%20defining%20the%20functions%20of%2054%20IIN-PRS%20tools) | Code for defining the functions of 54 IIN-PRS tools | Section 3.1 |
| [IIN-PRS agents](./Codes%20and%20data%20for%20IIN-PRS%20agents) | Core code for 35 agents based on 5 agent patterns (NPP-ReAct, TPP-ReAct, SCP-ReAct, KGP-ReAct, and KGP-EFA) and 7 LLMs | Sections 3.2 and 3.3.3 (Tables 2 and 5) |
| [KGP-EFA prototype](./Codes%20and%20data%20for%20IIN-PRS%20agents/prototype.py) | Code for the KGP-EFA agent interface and tool kit updates | Section 5.2.2 (Fig. 9) |
| [Operation of the KGP-EFA agent prototype](https://media.githubusercontent.com/media/ai4infrastructures/Smart-Agents-for-the-Pre-Rainfall-Scenarios-of-Interdependent-Infrastructure-Networks/main/Videos/Operation%20of%20the%20KGP-EFA%20agent%20prototype.mp4) | Operation of the KGP module driven by GPT-6.2 sol<br>Operation of the EFA module driven by GPT-6.2 sol | Section 4.1 (Fig. 6a)<br>Section 4.1 (Fig. 6b) |
| [Tool kit updating](https://raw.githubusercontent.com/ai4infrastructures/Smart-Agents-for-the-Pre-Rainfall-Scenarios-of-Interdependent-Infrastructure-Networks/main/Videos/Tool%20kit%20updating.mp4) | Updating the IIN-PRS tool kit using the developed prototype | Section 5.2.2 (Fig. 9b) |

### [Table S1. IIN-PRS tools, tasks, and evaluation criteria](./Table%20S1%20IIN-PRS%20tools%2C%20tasks%2C%20and%20evaluation%20criteria.xlsx)

| Worksheet | Specific content | Corresponding parts in the manuscript |
| --- | --- | --- |
| IIN-PRS tool inventory | Descriptions, input files, and output files for the 54 IIN-PRS tools | Section 3.1 |
| Tool knowledge graph | The IIN-PRS tool knowledge graph in Neo4j and examples of graph triples | Section 3.1.3 (Fig. 2c) |
| IIN-PRS task set | 164 Shelby County tasks across 3 categories and 4 pre-rainfall scenarios, plus 3 external validation cases | Sections 3.3.1 and 5.2.3 |
| Task success criteria | Required tool calls and engineering-result checks for each task | Section 3.3.2 |
| Model scope and tool validation | Model applicability, verification methods, and representative results | Section 3.1.1 |
| Expert-determined minimum steps | Expert assessments of the minimum number of execution steps per task | Section 3.3.2 |

### [Table S2. Agent performance comparisons](./Table%20S2%20Agent%20performance%20comparisons.xlsx)

| Worksheet | Specific content | Corresponding parts in the manuscript |
| --- | --- | --- |
| Agent performance | Agent-workflow and engineering-result SRs for the 5 agent patterns | Section 4.2 (Fig. 7 and Table 6) |
| Agent efficiency performance | MES, execution time, number of model calls, and token consumption | Section 4.3 (Fig. 8 and Table 7) |
| Ablation configurations | Components of the 5 agent patterns | Section 3.3.3 (Table 5) |
| Text-based retrieval comparison | Initial planning accuracy with KGP and BM25 | Section 3.2.1 |
| Deterministic workflow | Coverage of the deterministic workflow and comparison of its success rates with those of KGP-EFA | Section 3.3.3 |
| SP-01 to SP-06 performance | KGP-EFA performance when the algorithm, objective, or both are unspecified | Section 3.3.1 |
| LLM experimental settings | Model specifications, experimental settings, and hardware and software environments | Section 3.2.3 (Table 2) |
| Performance stability | Agent-workflow SRs across 3 repetitions for each agent pattern | Sections 3.3.3 and 4.2 |
| Agent preference survey | Survey question, information shown to respondents, and preferences | Sections 4.3 and 5.2.3 |
| External case performance | Success rates for the 3 external validation cases | Section 5.2.3 |
| Agent performance with TS | Success rates for task A-19 when KGP-EFA uses TS | Sections 3.1.1 and 3.3.1 |
| Previous study 1 comparison | KGP-EFA and TS-ReAct on 50 infrastructure recovery tasks | Section 2.2 |
| Previous study 2 comparison | KGP-EFA and TCG-TE on 50 lifeline network recovery tasks | Section 2.2 |

### [Table S3. Detailed experimental results](./Table%20S3%20Detailed%20experimental%20results.xlsx)

| Worksheet | Specific content | Corresponding parts in the manuscript |
| --- | --- | --- |
| Agent runs | Success and efficiency of 35 agents on the 164 Shelby County tasks | Sections 4.2 and 4.3 |
| External case runs | Results of each run on the 3 external validation cases | Section 5.2.3 |
| Deterministic workflow runs | Workflow and engineering results by task and rainfall scenario | Section 3.3.3 |
| Text-based retrieval runs | Initial planning results for KGP and BM25 by task | Section 3.2.1 |
| SP-01 to SP-06 runs | Algorithm and objective selection and task outcomes for each run | Section 3.3.1 |
| R-06 logs | Tool calls, inputs, and outputs for the 100-year rainfall scenario | Section 4.1 (Fig. 6) |
| Previous study 1 runs | KGP-EFA results by LLM and task for the comparison with TS-ReAct | Section 2.2 |
| Previous study 2 runs | KGP-EFA results by LLM and task for the comparison with TCG-TE | Section 2.2 |

## Code and data availability

This repository includes the core code for the five agent patterns and 54 IIN-PRS tools, the tool knowledge graph, and input data for the Shelby County case.

To request additional code, data, or implementation details, please contact the corresponding authors by email.
