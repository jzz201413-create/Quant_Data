import quant_engine

prices = [100.0, 105.0, 103.0, 110.0]

returns = quant_engine.calculate_returns(prices)

print("Prices:", prices)
print("Returns:", returns)

assert len(returns) == 3
assert abs(returns[0] - 0.05) < 1e-10

print("Python-Rust integration: PASS")
