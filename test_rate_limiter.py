from rate_limiter import rate_limiter
import time

print("=== TEST 1: limit 3 / 2 detik ===")
for i in range(5):
    ok, retry = rate_limiter.is_allowed("test_user", limit=3, window=2)
    print(f"req {i+1}: allowed={ok}, retry_after={retry}")
    time.sleep(0.1)

print("\n=== STATUS ===")
print(rate_limiter.get_status("test_user", window=2))

print("\n=== TEST 2: tunggu window lewat ===")
time.sleep(2.1)
ok, retry = rate_limiter.is_allowed("test_user", limit=3, window=2)
print(f"setelah tunggu: allowed={ok}, retry_after={retry}")

print("\n=== TEST 3: key terpisah ===")
ok_a, _ = rate_limiter.is_allowed("user_a", limit=2, window=60)
ok_b, _ = rate_limiter.is_allowed("user_b", limit=2, window=60)
print(f"user_a allowed={ok_a}, user_b allowed={ok_b}")

print("\n=== TEST 4: reset ===")
rate_limiter.reset("test_user")
print(rate_limiter.get_status("test_user", window=2))