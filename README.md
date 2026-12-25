## KGP-EFA agent demonstrations

### 1. Operation of the KGP-EFA agent prototype

**Which facilities should be restored first?** Task R-06 asks the agent to determine the recovery order of failed facilities in Shelby County under the 100-year rainfall scenario. The objective is to maximize cumulative population served.

Watch the **KGP-EFA agent** driven by **GPT-6.2 sol** in action. On the left, the KGP module generates an initial execution plan and a task-specific tool set. On the right, the EFA module calls the tools to simulate flooding with HEC-RAS and identify failed facilities.

<p align="center">
  <img src="./Videos/Shown%20in%20README/kgp-efa.gif" width="100%" alt="KGP generates an execution plan and EFA runs the tools for the Shelby County case.">
</p>

[Full video of the KGP-EFA agent prototype (MP4, 3:02)](https://media.githubusercontent.com/media/ai4infrastructures/Smart-Agents-for-the-Pre-Rainfall-Scenarios-of-Interdependent-Infrastructure-Networks/main/Videos/Operation%20of%20the%20KGP-EFA%20agent%20prototype.mp4)

### 2. Updating the IIN-PRS tool kit

**How can developers add a new tool to the IIN-PRS tool kit?** Here, a developer adds a tool for assessing network performance based on node accessibility.

Follow the steps on screen as the developer selects the Python file and the tool knowledge graph, specifies the function name, and describes the tool’s **purpose, input, output, and effect**.

<p align="center">
  <img src="./Videos/Shown%20in%20README/tool-kit-update.gif" width="100%" alt="The developer enters the tool description and the prototype confirms that the tool kit has been updated.">
</p>

[Full video of the tool kit update (MP4, 0:31)](https://raw.githubusercontent.com/ai4infrastructures/Smart-Agents-for-the-Pre-Rainfall-Scenarios-of-Interdependent-Infrastructure-Networks/main/Videos/Tool%20kit%20updating.mp4)
