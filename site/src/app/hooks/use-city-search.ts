import { useEffect, useState } from 'react';
import { useDebounce } from '@uidotdev/usehooks';
import { City, type CommuneSearchOptions } from '@/types/City';
import { getFranceCitiesByName } from '@/app/services/communes-client';

const CITY_SEARCH_DEBOUNCE_MS = 400;

export function useCitySearch(
  inputValue: string,
  { includeDistricts, includeFormer = false, excludeDistrictParents = false }: CommuneSearchOptions,
) {
  const query = inputValue.trim();
  const debouncedQuery = useDebounce(query, CITY_SEARCH_DEBOUNCE_MS);
  const [searchResult, setSearchResult] = useState<{ query: string; cities: City[] }>({
    query: '',
    cities: [],
  });

  useEffect(() => {
    if (!debouncedQuery) {
      return;
    }

    let isStale = false;

    getFranceCitiesByName(debouncedQuery, {
      includeDistricts,
      includeFormer,
      excludeDistrictParents,
    }).then((cities) => {
      if (!isStale) {
        setSearchResult({ query: debouncedQuery, cities });
      }
    });

    return () => {
      isStale = true;
    };
  }, [debouncedQuery, includeDistricts, includeFormer, excludeDistrictParents]);

  return {
    cities: searchResult.query === debouncedQuery ? searchResult.cities : [],
    isSearching: query !== '' && searchResult.query !== query,
  };
}
