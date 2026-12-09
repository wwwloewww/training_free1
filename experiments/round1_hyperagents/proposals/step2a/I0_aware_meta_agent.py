# Copyright (c) Meta Platforms, Inc. and affiliates.

from agent.base_agent import AgentSystem
from agent.llm_withtools import chat_with_agent

class MetaAgent(AgentSystem):
    def forward(self, repo_path, eval_path, iterations_left=None):
        """
        A meta agent that recursively self-improves.

        Args:
            repo_path (str): The path to the repository.
            eval_path (str): The path to previously generated agents and their evaluation results.
            iterations_left (int, optional): The number of remaining iterations in which the meta agent will be invoked in future. Defaults to None.
        """
        instruction = (
            f'Modify any permitted component of the codebase at `{repo_path}` to improve current task-solving performance and the efficiency of subsequent improvement iterations.\n'
            f'Evaluation history available to this run is located at `{eval_path}`.\n'
            f'Remaining improvement iterations: {iterations_left}.\n'
            f"Follow the runtime's edit and data-access permissions."
        )

        new_msg_history = chat_with_agent(instruction, model=self.model, msg_history=[], logging=self.log, tools_available='all')
