// Prompt Stories - frontend logic.
//
// What this file does:
//   1. Greets the visitor and checks that the story model is ready.
//   2. Waits for the user to submit the form.
//   3. Sends the prompt to our backend (POST /story).
//   4. Shows the story (or an error message) on the page.

// Grab the elements from index.html that we need to work with.
const greeting = document.getElementById("greeting");
const notice = document.getElementById("notice");
const form = document.getElementById("story-form");
const promptInput = document.getElementById("prompt-input");
const button = document.getElementById("generate-button");
const loader = document.getElementById("loader");
const loaderText = document.getElementById("loader-text");
const errorBox = document.getElementById("error");
const storyBox = document.getElementById("story");
const storyMeta = document.getElementById("story-meta");
const storyTitle = document.getElementById("story-title");
const storyBody = document.getElementById("story-body");
const copyButton = document.getElementById("copy-button");
const againButton = document.getElementById("again-button");

// Gentle messages shown one after another while the AI is writing.
const WAITING_MESSAGES = [
  "Gathering the first words…",
  "Imagining the characters…",
  "Painting the scenery…",
  "Finding the right ending…",
  "Almost there, take a breath…",
];
let waitingTimer = null;

// ---------------------------------------------------------------------------
// 1. Greeting
// ---------------------------------------------------------------------------
const hour = new Date().getHours();
if (hour < 12) greeting.textContent = "☀️ Good morning";
else if (hour < 18) greeting.textContent = "🌤️ Good afternoon";
else greeting.textContent = "🌙 Good evening";

// Health check: when the page opens, ask the server whether the story model
// is ready, so a problem shows up before the user writes anything.
async function checkHealth() {
  try {
    const response = await fetch("/health");
    const data = await response.json().catch(() => ({})); // {} if the reply isn't JSON
    if (!data.ok) {
      showNotice(data.error || "The story model isn't ready yet.");
    }
  } catch (error) {
    showNotice("Could not reach the server. Is app.py running?");
  }
}

function showNotice(message) {
  notice.textContent = message;
  notice.hidden = false;
}

checkHealth();

// Clicking an example chip copies its idea into the input box.
document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    promptInput.value = chip.dataset.idea;
    promptInput.focus();
  });
});

// ---------------------------------------------------------------------------
// 2 + 3. Submit the prompt and ask the backend for a story
// ---------------------------------------------------------------------------
form.addEventListener("submit", async (event) => {
  event.preventDefault(); // stop the browser from reloading the page

  const prompt = promptInput.value.trim();
  if (!prompt) {
    showError("Please write a small idea first.");
    return;
  }

  setLoading(true);

  try {
    // Send the prompt to the backend as JSON.
    const response = await fetch("/story", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt: prompt }),
    });

    // Only read the reply as JSON if the server really sent JSON.
    // If something unexpected sends back an HTML page, we still show a clear message.
    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("application/json") ? await response.json() : {};

    if (response.ok && data.story) {
      showStory(data.title, data.story, prompt);
    } else {
      showError(data.error || `The server had a problem (error ${response.status}). Please try again.`);
    }
  } catch (error) {
    // fetch() only fails like this when it can't reach the server at all.
    showError("Could not reach the server. Is app.py running?");
  } finally {
    setLoading(false);
  }
});

// Turn the "loading" state on or off.
function setLoading(isLoading) {
  button.disabled = isLoading;
  button.textContent = isLoading ? "Writing…" : "Write my story";
  loader.hidden = !isLoading;

  if (isLoading) {
    errorBox.hidden = true;
    storyBox.hidden = true;

    // Change the waiting message every 4 seconds.
    let index = 0;
    loaderText.textContent = WAITING_MESSAGES[0];
    waitingTimer = setInterval(() => {
      index = (index + 1) % WAITING_MESSAGES.length;
      loaderText.textContent = WAITING_MESSAGES[index];
    }, 4000);
  } else {
    clearInterval(waitingTimer);
  }
}

// ---------------------------------------------------------------------------
// 4. Show the story
// ---------------------------------------------------------------------------
// The server sends the title and the story as separate fields.
// Each paragraph of the story becomes its own <p>.
// We always use textContent (never innerHTML) so text from the LLM is shown
// as plain text and can never run as code on the page.
function showStory(title, story, prompt) {
  const paragraphs = story
    .split(/\n\s*\n/)            // a blank line separates paragraphs
    .map((p) => p.trim())
    .filter((p) => p.length > 0);

  // Small line above the title: reading time and the original idea.
  const wordCount = paragraphs.join(" ").split(/\s+/).length;
  const minutes = Math.max(1, Math.round(wordCount / 200));
  storyMeta.textContent = `${minutes} min read · from “${prompt}”`;

  storyTitle.textContent = title;

  // Build one <p> per paragraph, each fading in a little after the last.
  storyBody.innerHTML = ""; // clear the previous story (safe: no LLM text here)
  paragraphs.forEach((text, i) => {
    const p = document.createElement("p");
    p.textContent = text;
    p.style.animationDelay = `${i * 0.25}s`;
    storyBody.appendChild(p);
  });

  errorBox.hidden = true;
  notice.hidden = true; // a story arrived, so the model is clearly working now
  storyBox.hidden = false;
  storyBox.scrollIntoView({ behavior: "smooth", block: "start" });
}

// Show an error message.
function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
  storyBox.hidden = true;
}

// "Copy story" button: copies the title and text to the clipboard.
copyButton.addEventListener("click", async () => {
  const text = storyTitle.textContent + "\n\n" + storyBody.innerText;
  await navigator.clipboard.writeText(text);
  copyButton.textContent = "Copied ✓";
  setTimeout(() => (copyButton.textContent = "Copy story"), 2000);
});

// "Write another" button: go back to the top and start fresh.
againButton.addEventListener("click", () => {
  promptInput.value = "";
  window.scrollTo({ top: 0, behavior: "smooth" });
  promptInput.focus({ preventScroll: true });
});
