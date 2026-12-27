Assignment: Agentic AI Insurance Billing Assistant

Objective

Develop an AI-powered conversational assistant that allows customers to manage their insurance premiums and perform billing operations using natural language.

Functional Requirements

1. Intent Detection: Understand customer queries and route them to the appropriate functionality.
2. Check Balance: Retrieve outstanding premium amounts and due dates.
3. Make Payment: Process simulated premium payments after customer confirmation.
4. Payment History: Retrieve previous payment transactions.
5. Add Payment Method: Allow customers to register a dummy payment method.
6. Enroll AutoPay: Enable automatic recurring premium payments through simulated authorization.
7. Update Payment Method: Modify existing payment methods.
8. Wrap-up Menu: Exclude completed modules from subsequent menus, except Check Balance.

Technical Requirements

- Python and FastAPI for backend development.
- LangGraph or any suitable agentic AI framework.
- LLM integration and dynamic tool calling.
- SQLite or PostgreSQL for data storage.
- Conversation memory and state management.
- Guardrails, input validation and exception handling.
- Handle ambiguous user queries and backend API failures.

Expected Deliverables

- Complete source code in a GitHub repository.
- System architecture and workflow diagram.
- API documentation and setup instructions.
- Minimum 10 test cases covering positive and negative scenarios.
- Working demonstration of the AI assistant.

Guidelines

- Use free or open-source resources wherever possible.
- Use synthetic customer data and simulated payments.
- Do not hardcode conversational responses or store sensitive payment information.


Evaluation Criteria: Agent functionality, code quality, tool calling, conversation handling, error handling and documentation.
