// Run: node frontend/lib/pdfText.check.mjs
import assert from "node:assert/strict";
import { isReadablePassage, passageQuality } from "./pdfText.js";

const readable = "A patient and steady heart learns to listen before it answers, and finds wisdom in the quiet moments shared with friends and family.";

assert.equal(isReadablePassage(readable), true);
assert.ok(passageQuality(readable) > 0);
assert.equal(isReadablePassage("Contents Chapter One ............ 1 Chapter Two ............ 12"), false);
assert.equal(isReadablePassage("T h i s i s a b r o k e n p a g e w i t h m a n y s p a c e s."), false);
assert.equal(isReadablePassage("The chapter begins with a sentence that continues onto the next page without reaching its end"), false);

console.log("PDF passage checks passed");
