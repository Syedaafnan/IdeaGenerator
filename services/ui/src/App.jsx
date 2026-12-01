import { useCallback, useEffect, useState } from "react";
import Auth from "./Auth.jsx";
import Compare from "./Compare.jsx";
import Discover from "./Discover.jsx";
import History from "./History.jsx";
import ProfileForm from "./ProfileForm.jsx";
import Validate from "./Validate.jsx";
import { clearToken, getToken } from "./api.js";

const PAGES = [
  ["discover", "Discover"],
  ["validate", "Validate"],
  ["profile", "Profile"],
  ["history", "History"],
  ["compare", "Compare"],
];

function pageFromHash() {
  const name = window.location.hash.replace(/^#\/?/, "");
  return PAGES.some(([key]) => key === name) ? name : "discover";
}

export default function App() {
  const [token, setTokenState] = useState(getToken());
  const [page, setPage] = useState(pageFromHash());
  const [candidate, setCandidate] = useState(null);

  const go = useCallback((name) => {
    window.location.hash = `#/${name}`;
    setPage(name);
  }, []);

  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    const onExpired = () => setTokenState(null);
    window.addEventListener("hashchange", onHash);
    window.addEventListener("auth-expired", onExpired);
    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener("auth-expired", onExpired);
    };
  }, []);

  function logout() {
    clearToken();
    setTokenState(null);
  }

  if (!token) {
    return (
      <main>
        <Auth onAuthed={setTokenState} />
      </main>
    );
  }

  return (
    <>
      <header className="top">
        <strong>Idea Validator</strong>
        <nav aria-label="Main">
          {PAGES.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={page === key ? "tab active" : "tab"}
              aria-current={page === key ? "page" : undefined}
              onClick={() => go(key)}
            >
              {label}
            </button>
          ))}
        </nav>
        <button type="button" className="link" onClick={logout}>
          Log out
        </button>
      </header>
      <main>
        {page === "discover" && (
          <Discover
            goToProfile={() => go("profile")}
            onValidate={(item) => {
              setCandidate(item.idea);
              go("validate");
            }}
          />
        )}
        {page === "validate" && <Validate initialIdea={candidate} />}
        {page === "profile" && <ProfileForm />}
        {page === "history" && <History />}
        {page === "compare" && <Compare />}
      </main>
    </>
  );
}
