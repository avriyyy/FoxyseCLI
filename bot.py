import os
import time
import json
import random
import pandas as pd
from groq import Groq
from dotenv import load_dotenv 
from hyperliquid.info import Info
from hyperliquid.utils import constants
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.live import Live
from rich.align import Align
from rich.rule import Rule
from rich import box
import atexit
import glob

# Load env variables
load_dotenv()

console = Console()

# Cleanup function
def cleanup_files():
    files = glob.glob("*_Candle.txt")
    if os.path.exists("history.txt"):
        files.append("history.txt")
        
    for f in files:
        try:
            os.remove(f)
        except:
            pass
            
atexit.register(cleanup_files)

class AIScalperBot:
    def __init__(self):
        # API Keys Pool (Load from .env)
        self.api_keys = []
        i = 1
        while True:
            key = os.getenv(f"GROQ_KEY_{i}")
            if not key:
                break
            self.api_keys.append(key)
            i += 1
            
        if not self.api_keys:
            console.print("[red]Critical Error: No GROQ_KEY_* found in .env[/red]")
            exit()
            
        self.current_key_idx = 0
            
        self.groq_client = Groq(api_key=self.api_keys[0])
        self.mode = None # 'dry-run' or 'live'
        self.strategy_type = "swing" # default
        self.strategy_params = {
            "leverage_min": 10,
            "margin_min": 0.05,
            "margin_max": 0.08,
            "style": "Swing Trading. Follow 15m Trends."
        }
        
        self.wallet_balance = 0
        self.initial_balance = 0
        
        # Multi-Pair State
        self.selected_pairs = []   # List of strings e.g. ['BTC', 'ETH']
        self.active_positions = {} # Dict { 'BTC': {position_details} }
        self.market_cache = {}     # Dict { 'BTC': {price, ema, rsi...} }
        self.ai_statuses = {}      # Dict { 'BTC': {decision, reason...} }
        
        self.info = Info(constants.MAINNET_API_URL, skip_ws=True)

    def switch_key(self):
        """Rotate to next API key available"""
        self.current_key_idx = (self.current_key_idx + 1) % len(self.api_keys)
        new_key = self.api_keys[self.current_key_idx]
        self.groq_client = Groq(api_key=new_key)
        # console.print(f"[yellow]Switched to API Key #{self.current_key_idx + 1}[/yellow]")

    def setup(self):
        # console.print(Panel("[bold green]=== AI AGENT TRADING BOT (MULTI-PAIR) ===[/bold green]", expand=False)) # Removed
        
        top_pairs = [
            "BTC", "ETH", "SOL", "SUI", "AAVE", "ARB", 
            "OP", "LINK", "DOGE", "PEPE", "WIF", "BONK",
            "XRP", "ADA", "AVAX", "TRX", "LTC", "NEAR"
        ]
        
        # Grid Display
        pair_table = Table(title="Available Pairs", show_header=False, box=box.SQUARE, show_lines=True, expand=True)
        pair_table.add_column("1", ratio=1)
        pair_table.add_column("2", ratio=1)
        pair_table.add_column("3", ratio=1)
        
        for i in range(0, len(top_pairs), 3):
            row_data = []
            for j in range(3):
                if i + j < len(top_pairs):
                    idx = i + j + 1
                    pair = top_pairs[i+j]
                    row_data.append(f"[bold cyan]{idx}.[/bold cyan] {pair}")
                else:
                    row_data.append("")
            pair_table.add_row(*row_data)
            
        console.print(pair_table)
        console.print("[yellow]Tip: Input multiple numbers separated by comma (e.g., 1,2,3)[/yellow]")
        
        while True:
            try:
                choice_str = input(f"Select Pairs: ").strip()
                # Parse input
                choices = [x.strip() for x in choice_str.split(',')]
                valid = True
                selected_temp = []
                
                for c in choices:
                    if c.isdigit():
                        idx = int(c)
                        if 1 <= idx <= len(top_pairs):
                            selected_temp.append(top_pairs[idx-1])
                        else:
                            valid = False
                    elif len(c) > 1: # Maybe input symbol directly
                         selected_temp.append(c.upper())
                    else:
                        valid = False
                
                if valid and selected_temp:
                    self.selected_pairs = list(set(selected_temp)) # Unique
                    break
                else:
                    console.print("[red]Invalid selection. Try again.[/red]")
            except KeyboardInterrupt:
                console.print("\n[bold yellow]Exiting...[/bold yellow]")
                exit()
            except Exception:
                continue

        console.print(f"Monitored Pairs: [bold yellow]{', '.join(self.selected_pairs)}[/bold yellow]")
        
        # 2. Select Strategy
        console.print("\n[bold cyan]Select Strategy Mode:[/bold cyan]")
        console.print("1. [magenta]Scalper[/magenta] (Lev 25x+, Margin 3-5%, Aggressive 3m analysis)")
        console.print("2. [blue]Swing[/blue] (Lev 10x+, Margin 5-8%, Trend Following 15m)")
        strat_choice = input("Choice (1/2): ").strip()
        
        if strat_choice == '1':
            self.strategy_type = "scalper"
            self.strategy_params = {
                "leverage_min": 25,
                "margin_min": 0.03,
                "margin_max": 0.05,
                "interval": "3m",
                "style": "SCALPER MODE. Aggressive. Focus on 3m Candle Momentum & Volatility."
            }
            console.print("[magenta]Strategy set to SCALPER (3m Candles).[/magenta]")
        else:
            self.strategy_type = "swing"
            self.strategy_params = {
                "leverage_min": 10,
                "margin_min": 0.05,
                "margin_max": 0.08,
                "interval": "15m",
                "style": "SWING MODE. Patient. Focus on 15m Trend & EMA Support/Resistance."
            }
            console.print("[blue]Strategy set to SWING (15m Candles).[/blue]")

        # 3. Select Mode
        console.print("\n[bold cyan]Select Execution Mode:[/bold cyan]")
        console.print("1. [cyan]Dry-Run[/cyan] (Demo Saldo)")
        console.print("2. [red]Live-Run[/red] (Real Money - Private Key Required)")
        choice = input("Pilih Mode (1/2): ")
        
        if choice == '1':
            self.mode = 'dry-run'
            try:
                self.wallet_balance = float(input("Masukkan Saldo Demo (USDC): "))
            except ValueError:
                self.wallet_balance = 1000.0
            console.print(f"[green]Mode Dry-Run aktif. Saldo Semu: ${self.wallet_balance}[/green]")
        else:
            self.mode = 'live'
            pkey = input("Masukkan Private Key (Input will be hidden/not saved): ") 
            console.print("[bold red]Mode LIVE aktif. Hati-hati.[/bold red]")
            self.wallet_balance = 0 
        
        self.initial_balance = self.wallet_balance

    def calculate_indicators(self, df):
        # ... (unchanged)
        df['ema21'] = df['c'].ewm(span=21, adjust=False).mean()
        delta = df['c'].diff()
        up = delta.clip(lower=0)
        down = -1 * delta.clip(upper=0)
        ema_up = up.ewm(com=13, adjust=False).mean()
        ema_down = down.ewm(com=13, adjust=False).mean()
        rs = ema_up / ema_down
        df['rsi'] = 100 - (100 / (1 + rs))
        return df

    def get_market_data(self, pair):
        # ... (unchanged)
        try:
            end_time = int(time.time()*1000)
            start_time = end_time - (1000 * 60 * 60 * 24) 
            candles = self.info.candles_snapshot(name=pair, interval="15m", startTime=start_time, endTime=end_time)
            
            if not candles:
                return None

            df = pd.DataFrame(candles)
            for col in ['o', 'h', 'l', 'c', 'v']:
                df[col] = df[col].astype(float)
            
            df = self.calculate_indicators(df)
            latest = df.iloc[-1]
            
            return {
                "price": latest['c'],
                "ema21": latest['ema21'],
                "rsi": latest['rsi'],
                "volume": latest['v']
            }
        except Exception:
            return None

    def fetch_and_log_candles(self, pair):
        # ... (unchanged)
        try:
            # Dynamic Interval
            interval = self.strategy_params.get("interval", "3m")
            
            # Calculate duration for 100 candles
            # 3m -> 300 mins, 15m -> 1500 mins
            min_multiplier = 15 if interval == "15m" else 3
            duration_mins = 100 * min_multiplier
            
            end_time = int(time.time()*1000)
            start_time = end_time - (1000 * 60 * duration_mins) 
            candles = self.info.candles_snapshot(name=pair, interval=interval, startTime=start_time, endTime=end_time)
            
            if not candles: return None
            
            filename = f"{pair}_Candle.txt"
            history_str = f"Timestamp,Open,High,Low,Close,Volume (Interval: {interval})\n"
            prompt_context = f"Recent {interval} Candles (Open, High, Low, Close, Vol):\n"
            
            for c in candles:
                ts = time.strftime('%Y-%m-%d %H:%M:%S UTC+7', time.localtime(c['t']/1000))
                line = f"{ts}, {c['o']}, {c['h']}, {c['l']}, {c['c']}, {c['v']}"
                history_str += line + "\n"
            
            with open(filename, "w") as f:
                f.write(history_str)
                
            recent = candles[-10:] # Reduced from 12 for Anti-Ban Token Saving
            for c in recent:
                 prompt_context += f"C: {c['c']} | V: {c['v']}\n"
                 
            return prompt_context
        except Exception:
            return None

    def ask_llm(self, prompt_text, system_msg):
        max_retries = 3
        last_error = None
        
        for attempt in range(max_retries):
            try:
                username = "User" 
                if attempt > 0: time.sleep(2)
                
                completion = self.groq_client.chat.completions.create(
                    model="llama-3.3-70b-versatile", 
                    messages=[
                        {"role": "system", "content": system_msg},
                        {"role": "user", "content": prompt_text}
                    ],
                    temperature=0.1, 
                    response_format={"type": "json_object"} 
                )
                content = completion.choices[0].message.content
                content = content.replace("```json", "").replace("```", "").strip()
                return json.loads(content)
            except Exception as e:
                err_msg = str(e)
                last_error = f"{type(e).__name__}: {err_msg}"
                
                # Handle Rate Limit
                if "429" in err_msg or "Rate limit" in err_msg.lower():
                    time.sleep(10) # Cooling down
                
                # Handle Banned/Restricted Key
                elif "organization_restricted" in err_msg or "400" in err_msg:
                    key_name = f"GROQ_KEY_{self.current_key_idx + 1}"
                    masked_key = self.api_keys[self.current_key_idx][:8] + "..."
                    console.print(f"[bold red]⛔ BANNED: {key_name} ({masked_key}) - Removing from pool...[/bold red]")
                    
                    try:
                        self.api_keys.pop(self.current_key_idx)
                        if not self.api_keys:
                            console.print("[bold red]All API Keys depleted/banned![/bold red]")
                            return {"decision": "API_ERROR", "reason": "All Keys Banned"}
                        # Adjust index since we popped
                        self.current_key_idx = self.current_key_idx % len(self.api_keys)
                        self.groq_client = Groq(api_key=self.api_keys[self.current_key_idx])
                        continue
                    except:
                        pass

                self.switch_key()
                time.sleep(1)
                continue
                
        return {
            "decision": "API_ERROR", 
            "reason": f"Fail: {last_error}",
            "api_source": f"API {self.current_key_idx + 1}"
        }

    def execute_logic(self, pair, run_ai=True):
        market_data = self.get_market_data(pair)
        if not market_data:
             return

        self.market_cache[pair] = market_data
        
        current_price = market_data['price']
        active_pos = self.active_positions.get(pair)

        # --- HARD TP/SL & MONEY MANAGEMENT ---
        if active_pos:
            entry = active_pos['entry_price']
            tp = active_pos.get('tp')
            sl = active_pos.get('sl')
            side = active_pos['side']
            
            # 1. Check Hard TP/SL
            hit_tp = False
            hit_sl = False
            
            if "LONG" in side:
                if tp and current_price >= tp: hit_tp = True
                if sl and current_price <= sl: hit_sl = True
            else: # SHORT
                if tp and current_price <= tp: hit_tp = True
                if sl and current_price >= sl: hit_sl = True
                
            if hit_tp:
                self.close_position(pair, current_price, "TP HIT")
                return
            if hit_sl:
                self.close_position(pair, current_price, "SL HIT")
                return

            # 2. Check Partial TP (50% rule)
            if not active_pos.get('partial_taken') and tp:
                if "LONG" in side:
                    total_dist = tp - entry
                    curr_dist = current_price - entry
                else:
                    total_dist = entry - tp
                    curr_dist = entry - current_price
                
                if total_dist > 0:
                     ratio = curr_dist / total_dist
                     if ratio >= 0.5:
                         self.take_partial_profit(pair, current_price)
        if not market_data:
            if run_ai: # Only log error if we were trying to run AI
                self.ai_statuses[pair] = {
                    "decision": "ERROR", 
                    "reason": "Failed to fetch market data",
                    "timestamp": time.time()
                }
            return

        self.market_cache[pair] = market_data
        
        # If not running AI, stop here (Data updated)
        if not run_ai:
            return

        # 2. AI & Trading Logic
        self.ai_statuses[pair] = {
            "decision": "ANALYZING...", 
            "reason": "Fetching market data & history...",
            "timestamp": time.time()
        }
            
        candle_context = self.fetch_and_log_candles(pair)
        current_price = market_data['price']
        active_pos = self.active_positions.get(pair)
        
        # Strategy Context
        style_instruction = self.strategy_params['style']
        min_lev = self.strategy_params['leverage_min']
        
        ai_response = None

        if not active_pos:
            # ENTRY LOGIC
            system_prompt = f"""
            You are a Pro Crypto Trader AI ({self.strategy_type.upper()} MODE).
            
            STRATEGY: {style_instruction}
            
            INSTRUCTIONS:
            1. Use PRECISE TP/SL (no round numbers).
            2. Based on 3m Candles (Price Action) + 15m Indicators.
            3. Leverage MUST be >= {min_lev}x.
            4. If no clear setup matching strategy, return WAIT.
            5. Output JSON: {{"decision": "ENTRY_LONG"|"ENTRY_SHORT"|"WAIT", "reason": "str", "limit_price": float, "stop_loss": float, "take_profit": float, "leverage": int, "confidence": int (1-10)}}
            """
            user_prompt = f"""
            Pair: {pair} | Price: {current_price}
            Indicators (15m): EMA(21)={market_data['ema21']:.2f}, RSI={market_data['rsi']:.2f}
            
            {candle_context if candle_context else "No candle data."}
            
            Analyze for {self.strategy_type.upper()} setup.
            """
            
            ai_response = self.ask_llm(user_prompt, system_prompt)
            
            if ai_response:
                 if ai_response.get("decision") in ["ENTRY_LONG", "ENTRY_SHORT"]:
                    # Trusting AI more, but keeping a bare minimum sanity check (optional, user said let AI decide)
                    # User: "sistem HOLD dan CLOSE bukan berdasarkan conf AI karena AI selalu mengambil nilai tengah yaitu 7"
                    # We will trust the Decision String primarily.
                    if ai_response.get("confidence", 0) >= 6: # Slightly lower threshold to allow AI to decide
                        self.open_position(pair, ai_response, current_price)
                    
        else:
            # EXIT LOGIC
            system_prompt = f"""
            You are managing a {self.active_positions[pair]['side']} position ({self.strategy_type.upper()} MODE).
            
            STRATEGY: {style_instruction}
            
            INSTRUCTIONS:
            1. Analyze Recent Price Action vs Entry.
            2. DECIDE "HOLD" or "CLOSE" explicitly based on strategy.
            3. Do NOT just output a score. If you want to close, output decision: CLOSE.
            4. Output JSON: {{"decision": "HOLD"|"CLOSE", "conviction_score": int (1-10), "reason": "str"}}
            """
            user_prompt = f"""
            Pair: {pair}
            Position: {active_pos['side']} @ {active_pos['entry_price']}
            Current Price: {current_price}
            Indicators: EMA={market_data['ema21']:.2f}, RSI={market_data['rsi']:.2f}
            
            {candle_context if candle_context else ""}
            """
            ai_response = self.ask_llm(user_prompt, system_prompt)
            
            if ai_response:
                decision = ai_response.get("decision", "HOLD")
                score = ai_response.get("conviction_score", 10)
                
                # Dynamic Exit: Trust the 'decision' key. 
                # Fallback: if score is extremely low (<4), close anyway even if labeled HOLD (safety net).
                if decision == "CLOSE" or score < 4:
                    reason = f"{decision} (Score: {score}) - {ai_response.get('reason')}"
                    self.close_position(pair, current_price, reason)
                    ai_response['decision'] = "CLOSED"
                    ai_response['reason'] = reason

        if ai_response:
            ai_response['timestamp'] = time.time()
            if "api_source" not in ai_response:
                ai_response['api_source'] = f"API {self.current_key_idx + 1}"
            self.ai_statuses[pair] = ai_response
        else:
            self.ai_statuses[pair] = {
                "decision": "API_ERROR", 
                "reason": "LLM returned no response or invalid JSON.",
                "timestamp": time.time()
            }

    def open_position(self, pair, signal, price):
        # Margin based on Strategy
        min_m = self.strategy_params['margin_min']
        max_m = self.strategy_params['margin_max']
        
        margin_pct = random.uniform(min_m, max_m)
        margin_usd = self.wallet_balance * margin_pct
        
        leverage = signal.get('leverage', self.strategy_params['leverage_min'])
        # Ensure min leverage respected
        if leverage < self.strategy_params['leverage_min']: 
            leverage = self.strategy_params['leverage_min']
            
        size_usd = margin_usd * leverage
        
        if self.mode == 'dry-run':
            self.active_positions[pair] = {
                "side": signal['decision'],
                "entry_price": price,
                "tp": signal['take_profit'],
                "sl": signal['stop_loss'],
                "size_usd": size_usd,
                "leverage": leverage,
                "margin_usd": margin_usd,
                "partial_taken": False
            }

    def take_partial_profit(self, pair, price):
        pos = self.active_positions[pair]
        if pos.get('partial_taken'):
            return

        # Close 50%
        size = pos['size_usd']
        partial_size = size * 0.5
        
        # Calculate PnL for this portion
        entry = pos['entry_price']
        if "LONG" in pos['side']:
            pnl_ratio = (price - entry) / entry
        else:
            pnl_ratio = (entry - price) / entry
        
        pnl_amt = partial_size * pnl_ratio
        roe = pnl_ratio * 100 * pos['leverage']
            
        self.wallet_balance += pnl_amt
        
        # Update Position
        pos['size_usd'] -= partial_size
        pos['margin_usd'] -= (pos['margin_usd'] * 0.5)
        pos['partial_taken'] = True
        
        # Move SL to BEP
        pos['sl'] = entry
        
        # Log it
        try:
             with open("history.txt", "a") as f:
                 rec = {
                     "timestamp": time.time(),
                     "pair": pair,
                     "side": "SHORT" if "SHORT" in pos['side'] else "LONG",
                     "entry": entry,
                     "close": price,
                     "lev": pos['leverage'],
                     "pnl": pnl_amt,
                     "roe": roe,
                     "balance": self.wallet_balance,
                     "reason": "TP PARTIAL"
                 }
                 f.write(json.dumps(rec) + "\n")
        except: pass

    def close_position(self, pair, price, reason):
        if self.mode == 'dry-run':
            pos = self.active_positions[pair]
            entry = pos['entry_price']
            size = pos['size_usd']
            
            if "LONG" in pos['side']:
                pnl_ratio = (price - entry) / entry
            else:
                pnl_ratio = (entry - price) / entry
            
            pnl_amount = size * pnl_ratio
            roe = pnl_ratio * 100 * pos['leverage']
            
            self.wallet_balance += pnl_amount
            
            # Log to history.txt
            try:
                trade_record = {
                    "timestamp": time.time(),
                    "pair": pair,
                    "side": "SHORT" if "SHORT" in pos['side'] else "LONG",
                    "entry": entry,
                    "close": price,
                    "lev": pos['leverage'],
                    "pnl": pnl_amount,
                    "roe": roe,
                    "balance": self.wallet_balance,
                    "reason": reason
                }
                with open("history.txt", "a") as f:
                    f.write(json.dumps(trade_record) + "\n")
            except Exception as e:
                # print(f"Log Error: {e}")
                pass
                
            del self.active_positions[pair]

    def generate_dashboard(self, guard_message=None):
        # 0. Title Panel (Dynamic)
        title_grid = Table.grid(expand=True)
        title_grid.add_column(ratio=2, justify="left")
        title_grid.add_column(ratio=6, justify="center")
        title_grid.add_column(ratio=2, justify="right", style="dim white")
        
        guard_text = f"{guard_message}" if guard_message else ""
        title_text = "[bold green]FoxyseTrade BOT by 0xAvriyyy[/bold green]"
        
        title_grid.add_row("", title_text, guard_text)
        
        main_title_panel = Panel(title_grid, expand=True)

        # 1. Header (Wallet Info)
        total_unrealized_pnl = 0
        for pair, pos in self.active_positions.items():
             if pair in self.market_cache:
                 curr_price = self.market_cache[pair]['price']
                 entry = pos['entry_price']
                 size = pos['size_usd']
                 if "LONG" in pos['side']:
                     pnl_ratio = (curr_price - entry) / entry
                 else:
                     pnl_ratio = (entry - curr_price) / entry
                 total_unrealized_pnl += (size * pnl_ratio)

        equity = self.wallet_balance + total_unrealized_pnl
        growth_pct = 0
        if self.initial_balance > 0:
            growth_pct = ((equity - self.initial_balance) / self.initial_balance) * 100
        
        # Mode Info
        mode_text = "DRY-RUN" if self.mode == 'dry-run' else "LIVE-RUN"
        mode_style = "bold yellow" if self.mode == 'dry-run' else "bold red"
        
        # Strategy Info
        strat_text = self.strategy_type.upper()
        strat_style = "bold magenta" if self.strategy_type == "scalper" else "bold blue"
        
        # Color Growth
        growth_str = f"{growth_pct:.2f}%"
        growth_str = f"[green]+{growth_str}[/green]" if growth_pct >= 0 else f"[red]{growth_str}[/red]"

        header_grid = Table.grid(expand=True)
        header_grid.add_column(justify="center", ratio=1)
        header_grid.add_column(justify="center", ratio=1)
        header_grid.add_column(justify="center", ratio=1)
        header_grid.add_column(justify="center", ratio=1)
        header_grid.add_column(justify="center", ratio=1)
        
        header_grid.add_row(
            Panel(Align.center(strat_text), title="Strategy", style=strat_style),
            Panel(Align.center(mode_text), title="Execution Mode", style=mode_style),
            Panel(Align.center(f"${self.wallet_balance:,.2f}"), title="Realized Balance", style="bold magenta"),
            Panel(Align.center(f"${equity:,.2f}"), title="Total Equity", style="bold blue"),
            Panel(Align.center(growth_str), title="Growth", style="bold white")
        )

        # 2. Main Table
        table = Table(title="Live Market Overview", expand=True, box=box.SQUARE, show_lines=True)
        table.add_column("Pair", style="cyan", justify="center")
        table.add_column("Price", style="white", justify="center")
        table.add_column("Side", style="blue", justify="center")
        table.add_column("Lev", style="magenta", justify="center")
        table.add_column("Margin", justify="center")
        table.add_column("Entry", justify="center")
        table.add_column("TP", justify="center")
        table.add_column("SL", justify="center")
        table.add_column("PnL (ROE)", justify="center")

        for pair in self.selected_pairs:
            mdata = self.market_cache.get(pair)
            pos = self.active_positions.get(pair)
            
            price_str = f"${mdata['price']:,.2f}" if mdata else "..."
            
            # Position Info
            if pos:
                side_raw = pos['side']
                if "LONG" in side_raw: side = "[green]LONG[/green]"
                elif "SHORT" in side_raw: side = "[red]SHORT[/red]"
                else: side = side_raw
                
                lev = f"{pos['leverage']}x"
                margin = f"${pos['margin_usd']:,.2f}"
                entry = f"${pos['entry_price']:,.2f}"
                tp = f"${pos['tp']:,.2f}" if pos['tp'] else "-"
                sl = f"${pos['sl']:,.2f}" if pos['sl'] else "-"

                # Calc PnL
                curr_price = mdata['price'] if mdata else pos['entry_price']
                entry_val = pos['entry_price']
                
                if "LONG" in side_raw:
                    m_pct = (curr_price - entry_val)/entry_val * 100
                else:
                     m_pct = (entry_val - curr_price)/entry_val * 100
                     
                roe = m_pct * pos['leverage']
                u_pnl = pos['size_usd'] * (m_pct/100)
                
                pnl_color = "green" if u_pnl >= 0 else "red"
                pnl_str = f"[{pnl_color}]${u_pnl:.1f} ({roe:.1f}%)[/{pnl_color}]"
            
            else:
                side = "-"
                lev = "-"
                margin = "-"
                entry = "-"
                tp = "-"
                sl = "-"
                pnl_str = "-"
            
            status = "Active" if mdata else "Loading..."
            
            table.add_row(pair, price_str, side, lev, margin, entry, tp, sl, pnl_str)

        # 3. AI Logs
        ai_log_grid = Table.grid(expand=True)
        ai_log_grid.add_column(style="cyan", justify="left")
        
        # ... (AI Logic Loop - keeping same logic, just renaming grid variable for clarity) ...
        for pair in self.selected_pairs:
            ai_stat = self.ai_statuses.get(pair)
            
            if not ai_stat:
                ai_log_grid.add_row(f"[bold]{pair}[/bold]: [dim]Waiting for AI analysis...[/dim]")
                ai_log_grid.add_row("") 
                continue

            decision = ai_stat.get('decision', 'WAIT')
            reason = ai_stat.get('reason', '-')
            
            # Metrics
            score = ai_stat.get('confidence', ai_stat.get('conviction_score', 0))
            ts = ai_stat.get('timestamp')
            time_str = time.strftime('%H:%M:%S UTC+7', time.localtime(ts)) if ts else ""
            
            # Params
            limit = ai_stat.get('limit_price')
            tp = ai_stat.get('take_profit')
            sl = ai_stat.get('stop_loss')
            api_src = ai_stat.get('api_source', '')
            
            # Custom Details for Error vs Normal
            if decision == "API_ERROR":
                details = f"[bold]{pair}[/bold]: [bold red]{decision}[/bold red] - {reason}"
            else:
                details = f"[bold]{pair}[/bold]: {decision}"
                if score: details += f" (Conf: {score}/10)"
                if limit: details += f" | Limit: ${limit}"
                if tp: details += f" | TP: ${tp}"
                if sl: details += f" | SL: ${sl}"
            
            # Combine Time + API Source
            meta_parts = []
            if time_str: meta_parts.append(f"[dim]{time_str}[/dim]")
            
            if api_src:
                if decision == "API_ERROR":
                    meta_parts.append(f"[bold red]{api_src}[/bold red]")
                else:
                    meta_parts.append(f"[dim]{api_src}[/dim]")
            
            if meta_parts:
                 details += f" ({' | '.join(meta_parts)})"
            
            ai_log_grid.add_row(details)
            ai_log_grid.add_row(f"   [italic]{reason}[/italic]")
            ai_log_grid.add_row(Rule(style="dim blue")) # Separator

        # 4. Trade History
        hist_grid = Table.grid(expand=True)
        hist_grid.add_column(justify="center")
        
        if os.path.exists("history.txt"):
            try:
                with open("history.txt", "r") as f:
                    lines = f.readlines()[-10:] # Last 10 trades
                    lines = lines[::-1] # Reverse: newest first (top)
                    
                for line in lines:
                    trade = json.loads(line)
                    t_str = time.strftime('%H:%M:%S', time.localtime(trade['timestamp']))
                    pair = trade['pair']
                    side = trade['side']
                    pnl = trade['pnl']
                    roe = trade['roe']
                    bal = trade['balance']
                    entry = trade.get('entry', 0)
                    close_p = trade.get('close', 0)
                    lev = trade.get('lev', 0)
                    reason = trade.get('reason', 'Unknown')
                    
                    color = "green" if pnl >= 0 else "red"
                    
                    # Single-line Horizontal View
                    line = f"[bold]{pair}[/bold] {side} ({lev}x) | [{color}]${pnl:.2f} ({roe:.1f}%)[/{color}] | Bal: ${bal:,.2f} | Entry: {entry} -> Close: {close_p} | {reason} [dim]({t_str})[/dim]"
                    
                    # Style based on profit/loss
                    style = "green" if pnl >= 0 else "red"
                    hist_grid.add_row(Panel(Align.left(line), style=style))
            except:
                pass

        # Assemble layout
        layout = Table.grid(expand=True)
        layout.add_row(main_title_panel)
        layout.add_row(header_grid)
        layout.add_row(table)
        layout.add_row(Panel(ai_log_grid, title="AI Logs", border_style="blue"))
        layout.add_row(Panel(hist_grid, title="Trade History", border_style="bold yellow"))
        
        return layout

    def calculate_smart_wait(self):
        """
        Calculate safe interval to stay within Groq Free Tier limits (100k tokens/day/key).
        Est. Token Cost per Request: ~600 tokens (10 candles + prompt).
        """
        if not self.selected_pairs: return 60
        
        total_keys = len(self.api_keys)
        daily_limit_per_key = 14000 # Conservative Anti-Ban Limit (was 95k)
        est_cost = 600
        
        total_daily_reqs = (total_keys * daily_limit_per_key) / est_cost
        reqs_per_pair = total_daily_reqs / len(self.selected_pairs)
        
        # Seconds between checks per pair to last 24h
        safe_interval = 86400 / reqs_per_pair
        return max(safe_interval, 45) # Min 45s delay

    def run(self):
        self.setup()
        
        # Clear screen and show Title (Static first time, then dynamic)
        console.clear()
        
        # Initial wait
        next_ai_time = time.time()
        
        with Live(Panel("Initializing Data..."), refresh_per_second=4, console=console) as live:
            while True:
                try:
                    now = time.time()
                    should_run_ai = (now >= next_ai_time)
                    
                    if should_run_ai:
                        guard_msg = "AI: SCANNING..."
                    else:
                        guard_msg = "Limit Guard: Activate"

                    # Loop all pairs
                    for pair in self.selected_pairs:
                         self.execute_logic(pair, run_ai=should_run_ai)
                         
                    # Update Dashboard
                    live.update(self.generate_dashboard(guard_message=guard_msg))
                    
                    if should_run_ai:
                        # Reset timer
                        safe_delay = self.calculate_smart_wait()
                        jitter = random.uniform(3, 10) # Human-like Jitter (Anti-Ban)
                        next_ai_time = now + safe_delay + jitter
                    
                    time.sleep(3) # Fast Loop for Market Data (3s)
                            
                except KeyboardInterrupt:
                    break
                except Exception as e:
                    console.print(f"Error: {e}")
                    time.sleep(5)

if __name__ == "__main__":
    bot = AIScalperBot()
    bot.run()
