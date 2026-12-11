// Fake unsafe sample for the M02 safety scan. Never executed.
const { exec } = require("child_process");                     // node_child_process
import { spawn } from "node:child_process";                    // node_child_process

function run(input) {
  exec(input);
  const value = eval(input);                                   // node_eval
  const fn = new Function("a", input);                         // node_new_function
  const hosts = require("fs").readFileSync("/etc/hosts");      // absolute_path
  return [value, fn, hosts, spawn];
}

const token = "ghp_FAKE0123456789abcdefghijklmnopqrstuv";       // secret
module.exports = { run, token };
