# e2e/scripts

`test-dev.mjs` runs the main-flow specs against a development build of the frontend
(`npm --prefix e2e run test:dev`); `scripts/verify.py --browser` runs it too. React reports
missing keys and leaked effects only in a development build, so the same flows run against one.
