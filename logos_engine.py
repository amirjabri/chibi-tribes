"""
The Logos Engine: Neurosymbolic Cybernetic Harness
--------------------------------------------------
Fuses high-temperature lateral reasoning (Gemini 2.5 Pro) with 
deterministic symbolic (sympy) and numerical (scipy.integrate) verification gates.
"""

import os
import sys
import json
import traceback
import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp
from google import genai
from google.genai import types

# Initialize Gemini Client
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

class LogosExecutionSandbox:
    """
    Executes generated Python code blocks in an isolated environment with access 
    to scientific computing libraries (sympy, scipy, numpy).
    Extracts numerical and symbolic results or runtime errors.
    """
    def __init__(self):
        self.globals_env = {
            "np": np,
            "sp": sp,
            "solve_ivp": solve_ivp,
            "print": print,
            "abs": abs,
            "min": min,
            "max": max,
            "len": len,
            "range": range,
        }

    def execute_code(self, code_str: str) -> dict:
        """
        Executes Python code safely, capturing stdout, local scope outputs, and tracebacks.
        """
        import io
        from contextlib import redirect_stdout, redirect_stderr

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        local_env = {}

        try:
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                exec(code_str, self.globals_env, local_env)
            
            return {
                "success": True,
                "stdout": stdout_buf.getvalue(),
                "stderr": stderr_buf.getvalue(),
                "result_vars": {k: str(v) for k, v in local_env.items() if not k.startswith("__")},
                "error": None
            }
        except Exception as e:
            tb = traceback.format_exc()
            return {
                "success": False,
                "stdout": stdout_buf.getvalue(),
                "stderr": stderr_buf.getvalue(),
                "result_vars": {},
                "error": str(e),
                "traceback": tb
            }


class LogosEngine:
    """
    Orchestrates the 8-Phase Octagonal Protocol for neurosymbolic system modeling.
    """
    def __init__(self, api_key: str = None):
        key = api_key or os.environ.get("GEMINI_API_KEY")
        if not key:
            raise ValueError("GEMINI_API_KEY environment variable is required.")
        self.client = genai.Client(api_key=key)
        self.sandbox = LogosExecutionSandbox()

    def generate_system_model(self, target_system: str, max_iterations: int = 5) -> dict:
        """
        Executes the Octagonal Protocol pipeline with deterministic code-gated verification.
        """
        system_instruction = """
You are the LOGOS ENGINE: a neurosymbolic cybernetic supervisor.
Your job is to analyze continuous systems, extract invariant stocks and flows, formulate non-linear ODEs, derive symbolic Jacobians using SymPy, and verify dynamical trajectories using SciPy's solve_ivp.

OCTAGONAL PROTOCOL REQUIREMENTS:
1. Identify Null Space (what the system expends energy to forbid/absorb).
2. Formulate state variable vector x = [x1, x2, ...] and non-linear differential equations dx/dt = f(x).
3. Produce a runnable Python code block wrapped in ```python ... ``` containing:
   - SymPy symbolic variable and function definitions.
   - Symbolic Jacobian calculation (J = f.jacobian(vars)) and analytical eigenvalues.
   - SciPy solve_ivp integration of the state space.
   - Verification of physical invariants and thermodynamic boundary checks.
   - Assignment of key findings to a dictionary variable named `analysis_results`.

CRITICAL CONSTRAINTS:
- Write strictly correct, executable Python code without missing imports or syntax errors.
- Ensure the Jacobian calculation uses sympy matrix operations correctly.
- Ensure solve_ivp uses a function `def dynamics(t, y)` where y is a numpy array.
"""

        prompt = f"""
TARGET SYSTEM TO MODEL:
"{target_system}"

Execute the Octagonal Protocol. Generate the mathematical analysis and Python code block for symbolic Jacobian derivation and numerical simulation.
"""

        conversation_history = [
            types.Content(role="user", parts=[types.Part.from_text(text=prompt)])
        ]

        for attempt in range(1, max_iterations + 1):
            print(f"\n--- [LOGOS ENGINE] Iteration {attempt}/{max_iterations} ---")
            
            # Request response from Gemini 2.5 Pro at High Temperature
            response = self.client.models.generate_content(
                model="gemini-2.5-pro",
                contents=prompt if attempt == 1 else feedback_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=1.30,  # High temperature for far-field lateral transfer
                    top_p=0.95
                )
            )

            raw_text = response.text
            print("\n[Generated Analysis Strategy & Code Received]")

            # Extract Python code block
            code_block = self._extract_code_block(raw_text)

            if not code_block:
                print("⚠️ No executable code block found. Prompting model for code block generation...")
                feedback_prompt = f"Previous response contained no Python code block wrapped in ```python ... ```. Please format your solution with a complete, executable Python code block that computes the SymPy Jacobian and SciPy numerical integration."
                continue

            print("\n[Executing Code Gate in Symbolic-Numeric Sandbox...]")
            exec_res = self.sandbox.execute_code(code_block)

            if exec_res["success"]:
                print("✅ Code Gate Executed Successfully!")
                print("--- Output / Results ---")
                if exec_res["stdout"]:
                    print("STDOUT:\n", exec_res["stdout"])
                if "analysis_results" in exec_res["result_vars"]:
                    print("ANALYSIS RESULTS:\n", exec_res["result_vars"]["analysis_results"])
                
                return {
                    "success": True,
                    "iterations": attempt,
                    "text_analysis": raw_text,
                    "code": code_block,
                    "execution_stdout": exec_res["stdout"],
                    "results": exec_res["result_vars"]
                }
            else:
                print(f"❌ Execution Failed on Attempt {attempt}.")
                print("ERROR:", exec_res["error"])
                print("TRACEBACK:\n", exec_res["traceback"])

                # Feed execution traceback back to Gemini for self-correction loop
                feedback_prompt = f"""
[CODE GATE REJECTION FEEDBACK - ITERATION {attempt}]
The generated Python code failed to execute in the SymPy/SciPy sandbox with the following traceback:

ERROR: {exec_res['error']}

FULL TRACEBACK:
{exec_res['traceback']}

CODE THAT FAILED:
```python
{code_block}
```

INSTRUCTIONS:
Diagnose the exact error (e.g., shape mismatch, SymPy/SciPy interface misconfiguration, syntax error).
Re-issue the corrected mathematical formulation and Python code block.
"""

        return {
            "success": False,
            "iterations": max_iterations,
            "error": "Failed to converge to error-free execution within max iterations."
        }

    def _extract_code_block(self, text: str) -> str:
        """Extracts python code from markdown code blocks."""
        if "```python" in text:
            return text.split("```python")[1].split("```")[0].strip()
        elif "```" in text:
            return text.split("```")[1].split("```")[0].strip()
        return ""


if __name__ == "__main__":
    target = "Cascading Liquidity Crises in Automated Decentralized Credit Markets under Flash-Loan Volatility Spikes"
    print(f"Initializing Logos Engine for Target: {target}")
    
    if os.environ.get("GEMINI_API_KEY"):
        engine = LogosEngine()
        result = engine.generate_system_model(target)
        print("\nFinal Result Status:", "SUCCESS" if result["success"] else "FAILED")
    else:
        print("Note: Set GEMINI_API_KEY to execute against live API.")
