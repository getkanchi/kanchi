// Evaluates frontend/app/composables/useEnvironmentMatcher.ts on every case of a case file
// and prints the results as a JSON array. Used by tests/unit/test_ws_environment_matcher.py.
// Usage: node run_frontend_env_matcher.mjs <path to useEnvironmentMatcher.ts> <cases.json>
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const [matcherPath, casesPath] = process.argv.slice(2)
const { useEnvironmentMatcher } = await import(pathToFileURL(matcherPath).href)
const { matchesEnvironment } = useEnvironmentMatcher()
const cases = JSON.parse(readFileSync(casesPath, 'utf8'))
process.stdout.write(JSON.stringify(cases.map(c => matchesEnvironment(c.target, c.environment))))
