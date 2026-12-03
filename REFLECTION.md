# Reflection

## My process

I wanted to create something related to my interests in quantitative finance that I could also showcase on my portfolio. I decided to build OptionLab, an interactive options pricing and risk analysis platform. I started by defining the features and architecture before moving on to the pricing engine, strategy builder, Monte Carlo simulations, and frontend. I then focused on testing, reviewing, and deploying the application.

## AI tools and strategies

I primarily used ChatGPT and Claude Code. I used ChatGPT for planning, and reviewing development progress, while I used Claude Code in VS Code for implementation, testing, and debugging. I followed an agentic approach using a specification, incremental development, and a final code review.

## Why I chose this approach

I wanted to break the project into manageable stages rather than generate the entire application with one prompt. This made it easier to identify issues, make design decisions, and understand how the different components worked together. Keeping the mathematical calculations separate from the frontend also made testing easier.

## Where AI got it wrong

One major issue was that the frontend initially attempted to connect to localhost when deployed publicly. This would have prevented users from accessing the backend. Another issue occurred when GitHub Actions could not find the specified Python version for its Ubuntu environment. Both issues were identified through testing and resolved before the final submission. These experiences reinforced the importance of verifying AI-generated code rather than assuming it works.

## Growth throughout the semester

Before taking 15-113, I would have approached a project like this with broader prompts and less attention to testing and architecture. Throughout the semester, I learned how to provide more specific instructions, break projects into stages, use specifications, and incorporate automated testing. I also became more familiar with deployment, version control, and debugging AI-generated code.

## Future improvements

With more time, I would integrate live options market data, support American options, and add more advanced pricing models. I would also explore additional Monte Carlo variance reduction techniques and allow users to save and compare strategies. I think these features could make OptionLab a more comprehensive derivatives analytics platform.