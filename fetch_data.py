"""Research ke liye Fyers se data download (sirf haath se chalana: research_data workflow).
Har NSE stock ka: Daily (~7 saal), 1 ghanta (~2 saal), 15 min (~1 saal), 5 min (~6 mahine).
data/<TF>/<SYMBOL>.csv.gz me save hota hai.  MCX (Gold/Silver) chhod diya.
"""
import os, sys, time, traceback
import screener as S

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN = [("D", 2550), ("60", 730), ("15", 365), ("5", 180)]

def main():
    syms = [l.strip() for l in open(os.path.join(HERE, "symbols.txt"))
            if l.strip() and not l.startswith("#") and l.startswith("NSE:")]
    S.fyers_client()
    print("Fyers login OK,", len(syms), "stocks")
    t0 = time.time(); bad = []
    for k, sym in enumerate(syms, 1):
        name = sym.split(":")[1]
        fsym = S.fyers_symbol(sym)
        for tf, days in PLAN:
            out = os.path.join(HERE, "data", tf, f"{name}.csv.gz")
            if os.path.exists(out):
                continue
            try:
                d = S.fyers_hist(fsym, tf, days)
                if d.empty:
                    bad.append(f"{name} {tf}"); continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                d.index.name = "datetime"
                d.to_csv(out, compression="gzip")
            except Exception as ex:
                bad.append(f"{name} {tf}: {ex}")
                traceback.print_exc()
        print(f"{k}/{len(syms)} {name}  ({(time.time()-t0)/60:.1f} min)", flush=True)
    print("missing:", bad[:40], "count", len(bad))
    if S.FY_ERRS: print("Fyers errors:", S.FY_ERRS)

if __name__ == "__main__":
    main()
