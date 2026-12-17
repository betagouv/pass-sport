'use client';

import type { ContactRequestBody } from '@/app/api/contact/schema';

export const postContact = async (request: FormData, isProRequest: boolean): Promise<Response> => {
  // type casting because at this point no value are null
  const body: ContactRequestBody = {
    email: request.get('email') as string,
    firstname: request.get('firstname') as string,
    lastname: request.get('lastname') as string,
    message: request.get('message') as string,
    reason: request.get('reason') as ContactRequestBody['reason'],
    isProRequest,
  };

  const siret = request.get('siret') as string;
  const rna = request.get('rna') as string;
  const subject = request.get('subject') as string;

  if (siret) {
    body.siret = siret;
  }

  if (rna) {
    body.rna = rna;
  }

  if (subject) {
    body.subject = subject;
  }

  return fetch('/api/contact', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
};
