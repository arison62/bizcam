import { Button } from "@/components/ui/button";
import React from "react";

interface IndexProps {
  message: string;
  user?: {
    email: string;
  } | null;
}

export default function Index({ message, user }: IndexProps) {
  return (
    <div className="min-h-screen flex flex-col items-center justify-center bg-gray-50 dark:bg-gray-900">
      <h1 className="text-4xl font-bold text-blue-600 dark:text-blue-400">
        {message}
      </h1>
      <p className="mt-4 text-lg text-gray-700 dark:text-gray-300">
        {user ? `Connecté en tant que ${user.email}` : "Non connecté"}
      </p>
      <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
        BizCam – Plateforme de gestion d'entreprise
      </p>
      <Button>
        Connecter
      </Button>
    </div>
  );
}
