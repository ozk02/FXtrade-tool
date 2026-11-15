//+------------------------------------------------------------------+
//|                                              PricePercentEA.mq4   |
//|   価格と％で売買するEA                                            |
//|   楽天MT4 等の MetaTrader 4 で動作する自動売買プログラム          |
//|                                                                  |
//|   売買ロジック（StrategyMode で選ぶ。Python版/デモ画面と同じ）:   |
//|     0 = 逆張り  : anchorから EntryDropPct 動いたら反対に張る      |
//|     1 = 順張り  : 短期MAが長期MAを抜けた向きに乗る(MAクロス)     |
//|     2 = 自動切替: ADXがしきい値以上なら順張り、未満なら逆張り     |
//|                                                                  |
//|   決済の優先順位: 損切り → 利確 → トレーリング → 反対クロス       |
//|                   → ナンピン(逆張りのみ)                          |
//|                                                                  |
//|   安全のための仕組み:                                             |
//|     ・損切りは証券会社のサーバーにも置く(ServerStopLoss)。        |
//|       PCやMT4が止まっても損切りが実行される。                     |
//|     ・ナンピンを使うときは、増し玉を全部建てた合計で設定リスクに  |
//|       収まるよう、1回あたりのロットを割り引く。                   |
//|     ・基準価格やトレーリングの記録はMT4に保存し、再起動後も続ける。|
//|                                                                  |
//|   ※デモ口座で十分に検証してから使うこと。投資は自己責任。         |
//+------------------------------------------------------------------+
#property copyright "FXtrade-tool"
#property version   "2.00"
#property strict

#define OWNER_NONE   0
// 逆張りが建てた玉
#define OWNER_RANGE  1
// 順張りが建てた玉
#define OWNER_TREND  2
// 保存した基準価格を使い回す上限(24時間)
#define STATE_MAX_AGE_SEC 86400

//=== 入力パラメータ ===============================================
input string  Sec_Mode            = "===== 売買ロジック =====";
input int     StrategyMode        = 0;       // 0=逆張り / 1=順張り(MAクロス) / 2=自動切替(ADX)

input string  Sec_Range           = "===== 逆張り(価格と%) =====";
input int     Direction           = 0;       // 0=買い(押し目) / 1=売り(戻り)
input double  EntryDropPct        = 0.5;     // anchorから何%動いたらエントリ
input double  TakeProfitPct       = 1.0;     // 利確%(平均建値) 0=無効
input double  StopLossPct         = 2.0;     // 損切り%(平均建値) 0=無効(非推奨)
input bool    TrailAnchor         = true;    // ノーポジ時にanchorを有利方向へ追従

input string  Sec_Nanpin          = "===== ナンピン(逆張りのみ) =====";
input bool    NanpinEnabled       = false;   // ナンピン有効
input double  NanpinStepPct       = 0.5;     // 初回建値から何%ごとに増し玉
input int     MaxNanpin           = 3;       // 最大増し玉回数
input double  NanpinSizeMult      = 1.0;     // 増し玉ごとのロット倍率(>1でマーチン)

input string  Sec_Trend           = "===== 順張り(MAクロス) =====";
input ENUM_TIMEFRAMES SignalTimeframe = PERIOD_H1; // MAとADXを計算する時間足
input int     FastMAPeriod        = 20;      // 短期MA
input int     SlowMAPeriod        = 50;      // 長期MA
input ENUM_MA_METHOD MAMethod     = MODE_EMA;// MAの種類
input bool    AllowShort          = true;    // 売り(ショート)も使う
input double  MAStopLossPct       = 1.0;     // 順張りの損切り% 0=無効(非推奨)
input double  MATakeProfitPct     = 0.0;     // 順張りの利確% 0=クロスまで持つ

input string  Sec_Regime          = "===== 自動切替(ADX) =====";
input int     ADXPeriod           = 14;      // ADX期間
input double  ADXThreshold        = 25.0;    // これ以上ならトレンド相場(順張り)

input string  Sec_Trailing        = "===== トレーリングストップ(共通) =====";
input bool    TrailingEnabled     = true;    // トレーリング有効
input double  TrailingPct         = 0.5;     // 最有利値から何%戻したら手仕舞い
input double  TrailingActivatePct = 0.5;     // 含み益が何%でトレーリング開始(0=常時)

input string  Sec_Risk            = "===== ロット/リスク =====";
input double  RiskPerTradePct     = 1.0;     // 1トレードのリスク(口座残高%)
input double  FixedLots           = 0.0;     // >0なら固定ロット(リスク計算より優先)
input double  MaxLots             = 5.0;     // 最大ロット上限
input bool    ServerStopLoss      = true;    // 損切りを証券会社のサーバーにも置く(推奨)
input int     Slippage            = 10;      // 許容スリッページ(point)
input int     MagicNumber         = 20240601;// EA識別番号(他EAと重複しない値)

input string  Sec_Publish         = "===== ライブ配信(任意) =====";
input bool    PublishEnabled      = false;   // 口座状況を自分のサイトへ送信する
input string  PublishUrl          = "http://example.com:8080/api/live"; // 送信先URL
input string  PublishToken        = "";      // サイト側と同じトークン(半角英数字のみ)
input int     PublishIntervalSec  = 30;      // 送信間隔(秒)。短くしすぎない

//=== 内部状態（MT4に保存し、再起動後も引き継ぐ） ==================
double   g_anchor       = 0.0;      // 逆張りの基準価格
bool     g_anchorSet    = false;
double   g_trailBestPct = -1.0e9;   // 建玉中の最大含み益(%)
bool     g_trailActive  = false;
int      g_owner        = OWNER_NONE; // いまの建玉を建てたロジック
int      g_pending      = 0;        // 次に入る方向(+1買い/-1売り/0なし) 順張り用
datetime g_lastBar      = 0;        // クロス判定を済ませた足
datetime g_stateTime    = 0;        // 状態を最後に更新した時刻

//=== 保存しない作業用 ==============================================
datetime g_lastPublish  = 0;
datetime g_lastStopWarn = 0;
string   g_prefix       = "";

//+------------------------------------------------------------------+
int OnInit()
{
   if(StrategyMode < 0 || StrategyMode > 2)
   {
      Print("StrategyMode は 0(逆張り) / 1(順張り) / 2(自動切替) のいずれかを指定してください。");
      return(INIT_PARAMETERS_INCORRECT);
   }
   if(Direction != 0 && Direction != 1)
   {
      Print("Direction は 0(買い) か 1(売り) を指定してください。");
      return(INIT_PARAMETERS_INCORRECT);
   }
   if(StrategyMode != 0 && (FastMAPeriod < 1 || FastMAPeriod >= SlowMAPeriod || ADXPeriod < 1))
   {
      Print("FastMAPeriod は SlowMAPeriod より小さく、ADXPeriod は 1 以上にしてください。");
      return(INIT_PARAMETERS_INCORRECT);
   }
   if(StopLossPct <= 0 && StrategyMode != 1)
      Print("警告: StopLossPct が 0 のため、逆張りの建玉には損切りが一切かかりません。");
   if(MAStopLossPct <= 0 && StrategyMode != 0)
      Print("警告: MAStopLossPct が 0 のため、順張りの建玉には損切りが一切かかりません。");

   g_prefix = "PPEA_" + _Symbol + "_" + IntegerToString(MagicNumber) + "_";
   LoadState();

   Print("PricePercentEA 起動: ", _Symbol, " mode=", ModeName(),
         " nanpin=", (NanpinEnabled ? "ON" : "OFF"),
         " trailing=", (TrailingEnabled ? "ON" : "OFF"),
         " serverSL=", (ServerStopLoss ? "ON" : "OFF"));
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   SaveState();
   Comment("");
}

//+------------------------------------------------------------------+
//| 状態の保存/復元（MT4の「グローバル変数」に置く。F3で確認できる） |
//| ストラテジーテスターでは使わない（前回のテストの値が残るため）   |
//+------------------------------------------------------------------+
void SaveNum(string key, double value)
{
   string name = g_prefix + key;
   if(!GlobalVariableCheck(name) || GlobalVariableGet(name) != value)
      GlobalVariableSet(name, value);
}

double LoadNum(string key, double defaultValue)
{
   string name = g_prefix + key;
   if(GlobalVariableCheck(name)) return(GlobalVariableGet(name));
   return(defaultValue);
}

void SaveState()
{
   if(IsTesting()) return;
   SaveNum("anchor",      g_anchor);
   SaveNum("anchorSet",   (g_anchorSet ? 1.0 : 0.0));
   SaveNum("trailBest",   g_trailBestPct);
   SaveNum("trailActive", (g_trailActive ? 1.0 : 0.0));
   SaveNum("owner",       (double)g_owner);
   SaveNum("pending",     (double)g_pending);
   SaveNum("lastBar",     (double)g_lastBar);
   SaveNum("stateTime",   (double)g_stateTime);
}

void LoadState()
{
   if(IsTesting()) return;
   g_anchor       = LoadNum("anchor", 0.0);
   g_anchorSet    = (LoadNum("anchorSet", 0.0) > 0.5);
   g_trailBestPct = LoadNum("trailBest", -1.0e9);
   g_trailActive  = (LoadNum("trailActive", 0.0) > 0.5);
   g_owner        = (int)LoadNum("owner", OWNER_NONE);
   g_pending      = (int)LoadNum("pending", 0.0);
   g_lastBar      = (datetime)(long)LoadNum("lastBar", 0.0);
   g_stateTime    = (datetime)(long)LoadNum("stateTime", 0.0);

   // 長く止まっていた場合、古い基準価格やクロスの記憶は使わない。
   // （建玉に紐づくトレーリングの記録と担当ロジックは、建玉がある限り引き継ぐ）
   if(g_stateTime > 0 && TimeCurrent() - g_stateTime > STATE_MAX_AGE_SEC)
   {
      g_anchorSet = false;
      g_pending   = 0;
      Print("前回の停止から24時間以上たっているため、基準価格を取り直します。");
   }
}

//+------------------------------------------------------------------+
string ModeName()
{
   if(StrategyMode == 1) return("順張り(MAクロス)");
   if(StrategyMode == 2) return("自動切替(ADX)");
   return("逆張り(価格と%)");
}

int SignOfType(int orderType) { return(orderType == OP_BUY ? 1 : -1); }
int RangeOpType()             { return(Direction == 0 ? OP_BUY : OP_SELL); }

// 建玉を建てたロジックに応じた損切り%/利確%
double OwnerSL() { return(g_owner == OWNER_TREND ? MAStopLossPct   : StopLossPct); }
double OwnerTP() { return(g_owner == OWNER_TREND ? MATakeProfitPct : TakeProfitPct); }

// ロット桁数（lotstepから推定）
int LotDigits()
{
   double lotStep = MarketInfo(_Symbol, MODE_LOTSTEP);
   if(lotStep >= 1.0)  return(0);
   if(lotStep >= 0.1)  return(1);
   return(2);
}

// ナンピンで建玉が最大何倍になるか（1 + m + m^2 + ...）。
// 初回ロットをこの数で割り、全部建てた合計で設定リスクに収める。
double NanpinDivisor()
{
   if(!NanpinEnabled) return(1.0);
   double sum = 0.0;
   for(int k = 0; k <= MaxNanpin; k++) sum += MathPow(NanpinSizeMult, k);
   if(sum < 1.0) sum = 1.0;
   return(sum);
}

// このEAが持つ建玉を集計する
void Scan(int &count, double &totalLots, double &avgPrice, double &firstEntry, int &basketType)
{
   count = 0; totalLots = 0; avgPrice = 0; firstEntry = 0; basketType = -1;
   double weighted = 0; datetime firstTime = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != _Symbol || OrderMagicNumber() != MagicNumber) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      count++;
      totalLots += OrderLots();
      weighted  += OrderOpenPrice() * OrderLots();
      basketType = OrderType();
      if(firstTime == 0 || OrderOpenTime() < firstTime)
      {
         firstTime  = OrderOpenTime();
         firstEntry = OrderOpenPrice();
      }
   }
   if(totalLots > 0) avgPrice = weighted / totalLots;
}

// リスク%または固定ロットからロット数を決める。発注できない場合は 0 を返す。
double ComputeLots(int orderType, double slPct, double mult, double divisor)
{
   double lots;
   if(FixedLots > 0)
   {
      lots = FixedLots * mult;
   }
   else
   {
      double equity   = AccountEquity();
      double riskAmt  = equity * RiskPerTradePct / 100.0;
      double price    = (orderType == OP_BUY ? Ask : Bid);
      double usePct   = (slPct > 0 ? slPct : 1.0);
      double stopDist = price * usePct / 100.0;
      double tickVal  = MarketInfo(_Symbol, MODE_TICKVALUE);
      double tickSize = MarketInfo(_Symbol, MODE_TICKSIZE);
      if(tickSize <= 0 || tickVal <= 0) return(0);
      double lossPerLot = stopDist / tickSize * tickVal;
      if(lossPerLot <= 0) return(0);
      if(divisor < 1.0) divisor = 1.0;
      lots = riskAmt / lossPerLot / divisor * mult;
   }

   double lotStep = MarketInfo(_Symbol, MODE_LOTSTEP);
   double minL    = MarketInfo(_Symbol, MODE_MINLOT);
   double maxL    = MarketInfo(_Symbol, MODE_MAXLOT);
   if(lotStep <= 0) lotStep = 0.01;
   lots = MathFloor(lots / lotStep + 0.0000001) * lotStep;
   if(lots > MaxLots) lots = MaxLots;
   if(lots > maxL)    lots = maxL;
   if(lots < minL)
   {
      // 最小ロットに切り上げると設定したリスクを超えるので、発注しない。
      Print("発注を見送りました: 計算ロット ", DoubleToString(lots, 2), " が最小ロット ", DoubleToString(minL, 2),
            " 未満です。RiskPerTradePct を上げるか、FixedLots を指定してください。");
      return(0);
   }
   return(NormalizeDouble(lots, LotDigits()));
}

// 新規/増し玉の発注。成功したら true。
bool OpenOrder(int orderType, double slPct, double mult, double divisor, string tag)
{
   RefreshRates();
   double lots = ComputeLots(orderType, slPct, mult, divisor);
   if(lots <= 0) return(false);
   double price = NormalizeDouble((orderType == OP_BUY ? Ask : Bid), Digits);
   int ticket = OrderSend(_Symbol, orderType, lots, price, Slippage, 0, 0,
                          "PricePercentEA:" + tag, MagicNumber, 0,
                          (orderType == OP_BUY ? clrDodgerBlue : clrOrangeRed));
   if(ticket < 0)
   {
      Print("OrderSend 失敗 err=", GetLastError(), " (", tag, ")");
      return(false);
   }
   Print("発注 ", (orderType == OP_BUY ? "BUY" : "SELL"), " ", DoubleToString(lots, 2), " lots @ ",
         DoubleToString(price, Digits), " (", tag, ")");
   return(true);
}

// このEAの建玉を全決済
void CloseAll(string reason)
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != _Symbol || OrderMagicNumber() != MagicNumber) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      RefreshRates();
      double price = NormalizeDouble((OrderType() == OP_BUY ? Bid : Ask), Digits);
      if(!OrderClose(OrderTicket(), OrderLots(), price, Slippage, clrYellow))
         Print("OrderClose 失敗 err=", GetLastError());
   }
   Print("全決済: ", reason);
}

//+------------------------------------------------------------------+
//| 損切りを証券会社のサーバーにも置く                               |
//|                                                                  |
//| EAは損切りを自分でも判定するが、PCやMT4が止まるとそれは働かない。|
//| 同じ水準の損切り注文をサーバーに登録しておけば、EAが止まっていても|
//| 証券会社側で決済される。平均建値が変わったら(ナンピン後)付け直す。|
//+------------------------------------------------------------------+
void SyncServerStops(int basketType, double avgPrice)
{
   if(!ServerStopLoss) return;
   double slPct = OwnerSL();
   if(slPct <= 0 || avgPrice <= 0 || basketType < 0) return;

   int    sgn  = SignOfType(basketType);
   double want = NormalizeDouble(avgPrice * (1.0 - sgn * slPct / 100.0), Digits);

   // 現在値に近すぎる水準には置けない（証券会社の制限）。その場合はEA側の判定に任せる。
   RefreshRates();
   double minDist = MarketInfo(_Symbol, MODE_STOPLEVEL) * Point;
   if(basketType == OP_BUY  && want > Bid - minDist) return;
   if(basketType == OP_SELL && want < Ask + minDist) return;

   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderSymbol() != _Symbol || OrderMagicNumber() != MagicNumber) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      if(MathAbs(OrderStopLoss() - want) < Point * 0.5) continue;   // すでに同じ水準
      if(!OrderModify(OrderTicket(), OrderOpenPrice(), want, OrderTakeProfit(), 0, clrNONE))
      {
         if(TimeCurrent() - g_lastStopWarn >= 60)
         {
            g_lastStopWarn = TimeCurrent();
            Print("警告: サーバー側の損切りを設定できませんでした err=", GetLastError(),
                  " (水準 ", DoubleToString(want, Digits), ")。EA側の損切り判定は動いています。");
         }
      }
   }
}

// 発注直後に建玉を数え直し、サーバー側の損切りをすぐ置く
void ProtectNow()
{
   int count, basketType; double totalLots, avgPrice, firstEntry;
   Scan(count, totalLots, avgPrice, firstEntry, basketType);
   if(count > 0) SyncServerStops(basketType, avgPrice);
}

//+------------------------------------------------------------------+
//| 逆張り: 基準価格(anchor)を更新し、エントリ条件を満たしたら true  |
//+------------------------------------------------------------------+
bool RangeSignal(double refPrice, double &changePct)
{
   if(!g_anchorSet) { g_anchor = refPrice; g_anchorSet = true; }
   if(TrailAnchor)
   {
      if(Direction == 0) g_anchor = MathMax(g_anchor, refPrice);
      else               g_anchor = MathMin(g_anchor, refPrice);
   }
   changePct = (g_anchor > 0 ? (refPrice - g_anchor) / g_anchor * 100.0 : 0.0);

   bool hit = (Direction == 0 && changePct <= -EntryDropPct) ||
              (Direction == 1 && changePct >=  EntryDropPct);
   if(hit) g_anchorSet = false;   // 次のノーポジ局面で取り直す
   return(hit);
}

//+------------------------------------------------------------------+
//| 順張り: 確定した足で MA のクロスを調べる                         |
//| 戻り値: +1=ゴールデンクロス / -1=デッドクロス / 0=なし           |
//| 新しい足ができた最初のtickでだけ判定する（同じ足で二重に反応しない）|
//+------------------------------------------------------------------+
int DetectCross()
{
   datetime barTime = iTime(_Symbol, SignalTimeframe, 0);
   if(barTime == g_lastBar) return(0);
   bool firstRun = (g_lastBar == 0);
   g_lastBar = barTime;
   if(firstRun) return(0);   // 起動直後は、すでに過ぎたクロスには乗らない

   double fast1 = iMA(_Symbol, SignalTimeframe, FastMAPeriod, 0, MAMethod, PRICE_CLOSE, 1);
   double slow1 = iMA(_Symbol, SignalTimeframe, SlowMAPeriod, 0, MAMethod, PRICE_CLOSE, 1);
   double fast2 = iMA(_Symbol, SignalTimeframe, FastMAPeriod, 0, MAMethod, PRICE_CLOSE, 2);
   double slow2 = iMA(_Symbol, SignalTimeframe, SlowMAPeriod, 0, MAMethod, PRICE_CLOSE, 2);
   double now  = fast1 - slow1;
   double prev = fast2 - slow2;
   if(prev <= 0 && now > 0) return(1);
   if(prev >= 0 && now < 0) return(-1);
   return(0);
}

//+------------------------------------------------------------------+
void OnTick()
{
   PublishStatus();   // ライブ配信（PublishEnabled=false なら何もしない）
   Core();
   SaveState();
}

void Core()
{
   int count, basketType; double totalLots, avgPrice, firstEntry;
   Scan(count, totalLots, avgPrice, firstEntry, basketType);

   double bid = Bid, ask = Ask;
   g_stateTime = TimeCurrent();

   //--- 順張り/自動切替の準備（MAとADXを計算できるだけの足があるか） ---
   bool ready = true;
   if(StrategyMode != 0)
      ready = (iBars(_Symbol, SignalTimeframe) >= SlowMAPeriod + 2 * ADXPeriod + 5);

   int    cross       = 0;
   bool   trendRegime = false;
   double adx         = 0.0;
   if(StrategyMode != 0 && ready)
   {
      cross = DetectCross();
      if(cross == 1)       g_pending = 1;
      else if(cross == -1) g_pending = (AllowShort ? -1 : 0);
      adx = iADX(_Symbol, SignalTimeframe, ADXPeriod, PRICE_CLOSE, MODE_MAIN, 1);
      trendRegime = (adx >= ADXThreshold);
   }

   // いま新規に建てるならどちらのロジックが担当か
   int active = OWNER_RANGE;
   if(StrategyMode == 1)      active = OWNER_TREND;
   else if(StrategyMode == 2) active = (trendRegime ? OWNER_TREND : OWNER_RANGE);

   // 逆張りの基準価格は、逆張りが玉を持っていない間は常に更新し続ける
   bool   rangeHit  = false;
   double changePct = 0.0;
   if(StrategyMode != 1 && !(count > 0 && g_owner == OWNER_RANGE))
      rangeHit = RangeSignal(bid, changePct);

   //--- ノーポジ: エントリ判定 -----------------------------------
   if(count == 0)
   {
      g_trailBestPct = -1.0e9;
      g_trailActive  = false;
      g_owner        = OWNER_NONE;
      ShowStatus(0, 0, 0, changePct, active, adx, ready);

      if(!ready) { g_pending = 0; return; }   // 足が足りないうちは売買しない

      if(active == OWNER_TREND)
      {
         if(g_pending != 0)
         {
            int orderType = (g_pending > 0 ? OP_BUY : OP_SELL);
            g_pending = 0;
            if(OpenOrder(orderType, MAStopLossPct, 1.0, 1.0, "cross"))
            {
               g_owner = OWNER_TREND;
               ProtectNow();
            }
         }
      }
      else
      {
         g_pending = 0;   // 担当外のときに出たクロスは持ち越さない
         if(rangeHit)
         {
            if(OpenOrder(RangeOpType(), StopLossPct, 1.0, NanpinDivisor(), "entry"))
            {
               g_owner = OWNER_RANGE;
               ProtectNow();
            }
         }
      }
      return;
   }

   //--- 建玉あり: 建てたロジックが決済まで面倒を見る ----------------
   if(g_owner == OWNER_NONE)   // 再起動などで担当が分からないとき
      g_owner = (StrategyMode == 1 ? OWNER_TREND : OWNER_RANGE);
   if(g_owner == OWNER_RANGE) g_pending = 0;

   int    sgn       = SignOfType(basketType);
   double markPrice = (basketType == OP_BUY ? bid : ask);
   double movePct   = (markPrice - avgPrice) / avgPrice * sgn * 100.0;
   double slPct     = OwnerSL();
   double tpPct     = OwnerTP();

   ShowStatus(count, avgPrice, movePct, changePct, active, adx, ready);

   // 1) 損切り
   if(slPct > 0 && movePct <= -slPct) { g_pending = 0; CloseAll("stop loss"); return; }

   // 2) 利確
   if(tpPct > 0 && movePct >= tpPct)  { g_pending = 0; CloseAll("take profit"); return; }

   // 3) トレーリング
   if(TrailingEnabled)
   {
      if(movePct > g_trailBestPct) g_trailBestPct = movePct;
      if(!g_trailActive && movePct >= TrailingActivatePct) g_trailActive = true;
      if(g_trailActive && (g_trailBestPct - movePct) >= TrailingPct)
      {
         g_pending = 0;
         CloseAll("trailing stop");
         return;
      }
   }

   // 4) 順張りの玉: 反対方向のクロスで手仕舞い（g_pending が残るので次のtickでドテン）
   if(g_owner == OWNER_TREND)
   {
      if((basketType == OP_BUY && cross == -1) || (basketType == OP_SELL && cross == 1))
      {
         CloseAll("opposite cross");
         return;
      }
   }

   // 5) 逆張りの玉: ナンピン（増し玉）
   if(g_owner == OWNER_RANGE && NanpinEnabled)
   {
      int adds = count - 1;               // これまでの増し玉回数
      if(adds < MaxNanpin && firstEntry > 0)
      {
         double stepPct = NanpinStepPct * (adds + 1);
         double moveFromFirst = (markPrice - firstEntry) / firstEntry * sgn * 100.0;
         if(moveFromFirst <= -stepPct)
         {
            if(OpenOrder(basketType, StopLossPct, MathPow(NanpinSizeMult, adds), NanpinDivisor(),
                         "nanpin#" + IntegerToString(adds + 1)))
               ProtectNow();
            return;
         }
      }
   }

   // 6) サーバー側の損切りを最新の平均建値に合わせる
   SyncServerStops(basketType, avgPrice);
}

//+------------------------------------------------------------------+
//| ライブ配信: 口座状況を自分のサイトへ JSON で送信する               |
//|                                                                  |
//| ※ WebRequest は同期処理（応答を待つ間EAが止まる）なので、        |
//|   PublishIntervalSec で間引き、タイムアウトも短くしてある。       |
//| ※ 事前に [ツール]→[オプション]→[エキスパートアドバイザ] の      |
//|   「WebRequest を許可する URL リスト」に送信先を登録すること。    |
//+------------------------------------------------------------------+
string JsonEscape(string text)
{
   StringReplace(text, "\\", "\\\\");
   StringReplace(text, "\"", "\\\"");
   return(text);
}

void PublishStatus()
{
   if(!PublishEnabled) return;
   if(PublishToken == "" || PublishUrl == "") return;
   if(TimeCurrent() - g_lastPublish < PublishIntervalSec) return;
   g_lastPublish = TimeCurrent();

   // --- 保有ポジションを集計 ---
   string posJson = "";
   int    cnt = 0;
   double openProfit = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES)) continue;
      if(OrderMagicNumber() != MagicNumber) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      double p = OrderProfit() + OrderSwap() + OrderCommission();
      openProfit += p;
      if(cnt > 0) posJson += ",";
      posJson += StringFormat("{\"side\":\"%s\",\"symbol\":\"%s\",\"lots\":%.2f,\"open_price\":%.5f,\"profit\":%.2f}",
                              (OrderType() == OP_BUY ? "BUY" : "SELL"), OrderSymbol(),
                              OrderLots(), OrderOpenPrice(), p);
      cnt++;
   }

   // --- 本日の確定損益 ---
   double todayProfit = 0;
   int    todayTrades = 0;
   datetime dayStart = iTime(_Symbol, PERIOD_D1, 0);
   for(int j = OrdersHistoryTotal() - 1; j >= 0; j--)
   {
      if(!OrderSelect(j, SELECT_BY_POS, MODE_HISTORY)) continue;
      if(OrderMagicNumber() != MagicNumber) continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL) continue;
      if(OrderCloseTime() < dayStart) continue;
      todayProfit += OrderProfit() + OrderSwap() + OrderCommission();
      todayTrades++;
   }

   double marginLevel = (AccountMargin() > 0) ? AccountEquity() / AccountMargin() * 100.0 : 0;
   string note = ModeName();
   if(NanpinEnabled)   note += " +ナンピン";
   if(TrailingEnabled) note += " +トレーリング";

   string json = "{";
   json += StringFormat("\"account\":\"%d\",\"broker\":\"%s\",\"symbol\":\"%s\",\"currency\":\"%s\",",
                        AccountNumber(), JsonEscape(AccountCompany()), _Symbol, AccountCurrency());
   json += StringFormat("\"balance\":%.2f,\"equity\":%.2f,\"margin_level\":%.2f,",
                        AccountBalance(), AccountEquity(), marginLevel);
   json += StringFormat("\"profit_open\":%.2f,\"profit_today\":%.2f,\"trades_today\":%d,",
                        openProfit, todayProfit, todayTrades);
   json += "\"note\":\"" + JsonEscape(note) + "\",";
   json += "\"positions\":[" + posJson + "]}";

   // 文字列をUTF-8のバイト列にする。日本語は1文字が3バイトになるので、長さは
   // 文字数ではなく変換結果から取る（末尾に付く終端の0は送らない）。
   char post[], result[];
   string resultHeaders;
   int bytes = StringToCharArray(json, post, 0, WHOLE_ARRAY, CP_UTF8);
   if(bytes > 0) ArrayResize(post, bytes - 1);
   string headers = "Content-Type: application/json\r\nX-Auth-Token: " + PublishToken + "\r\n";

   ResetLastError();
   int res = WebRequest("POST", PublishUrl, headers, 3000, post, result, resultHeaders);
   if(res == -1)
      Print("ライブ配信の送信に失敗 err=", GetLastError(),
            " / URLが未許可の可能性があります。[ツール]→[オプション]→[エキスパートアドバイザ]の",
            "「WebRequestを許可するURLリスト」に ", PublishUrl, " を追加してください。");
   else if(res != 200)
      Print("ライブ配信サーバーが HTTP ", res, " を返しました: ", CharArrayToString(result));
}

//+------------------------------------------------------------------+
void ShowStatus(int count, double avg, double movePct, double changePct, int active, double adx, bool ready)
{
   string s = "PricePercentEA  [" + _Symbol + "]  " + ModeName() + "\n";
   if(StrategyMode == 2)
      s += "相場判定: ADX " + DoubleToString(adx, 1) + " → " +
           (active == OWNER_TREND ? "トレンド(順張り)" : "レンジ(逆張り)") + "\n";
   if(!ready)
      s += "準備中: MA/ADXの計算に必要な足がまだ足りません\n";

   s += "建玉数: " + IntegerToString(count);
   if(count > 0)
   {
      s += "  担当: " + (g_owner == OWNER_TREND ? "順張り" : "逆張り");
      s += "  平均建値: " + DoubleToString(avg, Digits);
      s += "  損益: " + DoubleToString(movePct, 3) + "%";
      if(TrailingEnabled)
         s += "  (最高益: " + DoubleToString(g_trailBestPct, 3) + "% / トレール" + (g_trailActive ? "ON" : "待機") + ")";
   }
   else if(StrategyMode != 1)
   {
      s += "  anchor: " + DoubleToString(g_anchor, Digits) + "  乖離: " + DoubleToString(changePct, 3) + "%";
   }
   s += "\n口座残高: " + DoubleToString(AccountEquity(), 0);
   Comment(s);
}
//+------------------------------------------------------------------+
