import os
import sys
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.prompt import Prompt, Confirm
from rich.markdown import Markdown

# Import from local modules
from engine import NL2SQLEngine

def main():
    console = Console()
    
    # Load environment variables
    load_dotenv()
    
    db_url = os.getenv("DATABASE_URL")
    region = os.getenv("AWS_REGION", "us-east-1")
    model_id = os.getenv("BEDROCK_MODEL_ID", "us.deepseek.r1-v1:0")
    
    if not db_url:
        console.print("[bold red]Error: DATABASE_URL environment variable is missing.[/bold red]")
        sys.exit(1)
        
    console.print(Panel.fit(
        f"[bold blue]NL2SQL Interactive CLI[/bold blue]\n\n"
        f"Database: [green]{db_url.split('@')[-1] if '@' in db_url else db_url}[/green]\n"
        f"Model: [cyan]{model_id}[/cyan]", 
        title="Welcome", border_style="blue"
    ))
    
    with console.status("[bold green]Connecting to database and initializing engine..."):
        try:
            engine = NL2SQLEngine.from_url(db_url, region_name=region, model_id=model_id)
            # Ensure we can reflect the schema
            engine.get_schema()
        except Exception as e:
            console.print(f"[bold red]Initialization failed:[/bold red] {e}")
            sys.exit(1)

    console.print("[bold green]Ready![/bold green] Type your question, or [bold yellow]'exit'[/bold yellow] / [bold yellow]'quit'[/bold yellow] to stop.\n")
    
    while True:
        try:
            prompt = console.input("[bold magenta]User ❯ [/bold magenta]").strip()
            if not prompt:
                continue
            if prompt.lower() in ('exit', 'quit'):
                console.print("[bold green]Goodbye![/bold green]")
                break
                
            with console.status("[bold cyan]Processing your request...[/bold cyan]"):
                result = engine.process(prompt)
                
            _display_result(console, engine, result)

        except KeyboardInterrupt:
            console.print("\n[bold yellow]Exiting...[/bold yellow]")
            break
        except Exception as e:
            console.print(f"\n[bold red]Error:[/bold red] {e}")

def _display_result(console: Console, engine: NL2SQLEngine, result: dict):
    # Print the SQL that was generated
    if result.get("sql"):
        console.print(Panel(result["sql"], title=f"[bold cyan]Generated SQL ({result.get('operation', 'Unknown')})[/bold cyan]", border_style="cyan"))

    if result["status"] == "awaiting_confirmation":
        console.print("[bold yellow]This operation modifies the database and requires confirmation.[/bold yellow]")
        approve = Confirm.ask("[bold red]Do you want to execute this query?[/bold red]")
        
        with console.status("[bold cyan]Executing...[/bold cyan]"):
            final_result = engine.confirm(result["thread_id"], approve=approve)
            
        if final_result["status"] == "cancelled":
            console.print("[bold yellow]Operation cancelled by user.[/bold yellow]")
            return
        elif final_result["status"] == "error":
            console.print(f"[bold red]Execution Error:[/bold red] {final_result.get('error')}")
            return
            
        result = final_result # replace with the new result to print the table/answer

    if result["status"] == "error":
        console.print(f"[bold red]Error:[/bold red] {result.get('error')}")
        return

    # Print data table if we got rows back
    rows = result.get("rows", [])
    if rows:
        table = Table(show_header=True, header_style="bold magenta", border_style="dim")
        # Add columns based on keys of the first row
        for key in rows[0].keys():
            table.add_column(str(key))
            
        # Add rows
        for row in rows:
            table.add_row(*[str(val) for val in row.values()])
            
        console.print(table)
        console.print(f"[dim]Total rows returned: {len(rows)}[/dim]")
    elif result.get("operation") in ["DML", "DDL"] and result["status"] == "completed":
        console.print(f"[bold green]Success![/bold green] Rows affected: {result.get('rowcount', 0)}")
    elif result["status"] == "completed":
        console.print("[dim]Query executed successfully, but returned no rows.[/dim]")

    # Print the natural language summary
    if result.get("answer"):
        console.print("\n[bold green]Answer ❯ [/bold green]", end="")
        console.print(result["answer"])
    
    console.print()

if __name__ == "__main__":
    main()
